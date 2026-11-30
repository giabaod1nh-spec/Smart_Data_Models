"""Authenticated loopback-only API factory; startup never opens a writer."""
import asyncio
from contextlib import asynccontextmanager
import hmac
import re
import sqlite3
import time
import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from de.gold_runtime.business_publication import DivergentResult
from de.gold_runtime.business_reader import StaleGoldSelection, IncompleteGoldResult
from de.gold_runtime.business_selection import QueryBudgetExceeded, QueryTimeout,check_deadline
from de.gold_runtime.checkpoint_store import CoreStateFault
from de.gold.business import ResourceLimit
from de.gold_serving.admission import BoundedWorkers, ServingBusy
from de.gold_serving.errors import ServingError
from de.gold_serving.selectors import integer, parameters, run_key, selection_query, token
from de.gold_serving.service import GoldService, header
from de.gold_serving.sessions import InvalidCursor, SelectionExpired

PREFIX='/internal/gold/v1'


def create_app(registry, *, internal_token, cursor_key):
    if (not isinstance(internal_token,str) or not 32<=len(internal_token)<=1024
            or any(not 33<=ord(c)<=126 for c in internal_token) or internal_token==cursor_key):
        raise ValueError('Separate nonblank internal and cursor secrets of at least 32 bytes are required')
    service=GoldService(registry,cursor_key)
    data_workers,metadata_workers=BoundedWorkers(2),BoundedWorkers(2)

    @asynccontextmanager
    async def lifespan(app):
        yield
        data_workers.close()
        metadata_workers.close()
        until=time.monotonic()+10
        while (data_workers.pending() or metadata_workers.pending()) and time.monotonic()<until:
            await asyncio.sleep(0.01)
        service.close()

    app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    app.state.gold_service=service
    def close():
        data_workers.close()
        metadata_workers.close()
        service.close()
    app.state.close=close

    @app.middleware('http')
    async def authenticate(request,call_next):
        started=time.perf_counter()
        supplied=request.headers.get('authorization','')
        request_id=request.headers.get('x-request-id','')
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',request_id):
            request_id=str(uuid4())
        request.state.request_id=request_id
        # Reject before query validation, route lookup or dependency access.
        if not hmac.compare_digest(supplied.encode(),('Bearer '+internal_token).encode()):
            response=JSONResponse(ServingError(401,'INTERNAL_UNAUTHORIZED','Internal authentication required.').body(request_id),status_code=401)
        else:
            try:
                response=await call_next(request)
            except Exception:
                response=JSONResponse(ServingError(500,'GOLD_INTERNAL_ERROR','Gold serving failed.').body(request_id),status_code=500)
        response.headers['X-Request-Id']=request_id
        response.headers['Cache-Control']='no-store'
        route=getattr(request.scope.get('route'),'path','unmatched')
        logging.getLogger('gold_serving').info('gold_request %s',dict(requestId=request_id,route=route,
            status=response.status_code,seconds=time.perf_counter()-started,
            dataTasks=data_workers.pending(),metadataTasks=metadata_workers.pending()))
        return response

    @app.exception_handler(ServingError)
    async def error_handler(request,error):
        response=JSONResponse(error.body(request.state.request_id),status_code=error.status)
        if error.status in (429,503):
            response.headers['Retry-After']='1' if error.status==429 else '2'
        return response

    async def execute(request,function,*args,metadata=False):
        try:
            return await (metadata_workers if metadata else data_workers).run(function,*args,timeout=2 if metadata else 8)
        except ServingError:
            raise
        except InvalidCursor:
            raise ServingError(400,'INVALID_CURSOR','Invalid selection cursor.') from None
        except SelectionExpired:
            raise ServingError(410,'SELECTION_EXPIRED','Selection expired; reopen the intended selector.') from None
        except StaleGoldSelection:
            raise ServingError(409,'SELECTION_CHANGED','Gold publication changed; reload the same selector.') from None
        except ServingBusy:
            raise ServingError(429,'GOLD_SERVING_BUSY','Gold serving is busy.',retryable=True) from None
        except (QueryBudgetExceeded,ResourceLimit):
            raise ServingError(422,'QUERY_BUDGET_EXCEEDED','Gold query exceeds a declared resource budget.') from None
        except (QueryTimeout,TimeoutError,asyncio.TimeoutError):
            raise ServingError(504,'QUERY_TIMEOUT','Gold query deadline exhausted.',retryable=True) from None
        except IncompleteGoldResult:
            raise ServingError(502,'GOLD_MANIFEST_INCOMPLETE','Physical Gold manifest is incomplete.') from None
        except DivergentResult:
            raise ServingError(502,'GOLD_MANIFEST_DIVERGENT','Physical Gold integrity verification failed.') from None
        except CoreStateFault:
            raise ServingError(502,'GOLD_AUTHORITY_INTEGRITY','Gold authority identity or integrity differs.') from None
        except sqlite3.OperationalError as exc:
            locked=any(word in str(exc).lower() for word in ('locked','busy'))
            raise ServingError(503,'GOLD_AUTHORITY_LOCKED' if locked else 'GOLD_AUTHORITY_UNAVAILABLE',
                               'Gold authority unavailable.',retryable=True) from None
        except sqlite3.DatabaseError:
            raise ServingError(502,'GOLD_AUTHORITY_INTEGRITY','Gold authority integrity verification failed.') from None
        except (FileNotFoundError,PermissionError):
            raise ServingError(503,'GOLD_AUTHORITY_UNAVAILABLE','Gold authority unavailable.',retryable=True) from None
        except (ConnectionError,OSError):
            raise ServingError(503,'GOLD_SERVING_UNAVAILABLE','Gold serving dependency unavailable.',retryable=True) from None
        except LookupError:
            raise ServingError(404,'INTERSECTION_NOT_FOUND','Historical intersection is unavailable.') from None
        except Exception:
            raise ServingError(500,'GOLD_INTERNAL_ERROR','Gold serving failed.') from None

    @app.get(PREFIX+'/health')
    async def health(request:Request):
        parameters(request.query_params.multi_items(),set())
        return dict(header(request.state.request_id),state='UP')

    @app.get(PREFIX+'/runs')
    async def runs(request:Request):
        args=parameters(request.query_params.multi_items(),{'limit','cursor'})
        limit=integer(args.get('limit','10'),minimum=1,maximum=25)
        cursor=token(args['cursor']) if 'cursor' in args else None
        return await execute(request,service.catalog,limit,cursor,request.state.request_id,metadata=True)

    @app.get(PREFIX+'/runs/{key}')
    async def detail(request:Request,key:str):
        parameters(request.query_params.multi_items(),set())
        return await execute(request,service.run_detail,run_key(key),request.state.request_id,metadata=True)

    @app.get(PREFIX+'/publication')
    async def publication(request:Request):
        query=selection_query(request.query_params.multi_items(),publication=True)
        data,etag,_,_,_=await execute(request,service.publication,query,metadata=True)
        headers={'ETag':etag,'X-Verified-At':header(request.state.request_id)['verifiedAt']}
        if request.headers.get('if-none-match')==etag:
            return Response(status_code=304,headers=headers)
        return JSONResponse(data,headers=headers)

    @app.get(PREFIX+'/overview')
    async def overview(request:Request):
        query=selection_query(request.query_params.multi_items())
        return page_response(await execute(request,service.overview,query,request.state.request_id))

    def page_response(value):
        response=JSONResponse(value)
        if len(response.body)>512*1024:
            raise ServingError(422,'QUERY_BUDGET_EXCEEDED','Encoded response page exceeds 512 KiB.')
        return response

    @app.get(PREFIX+'/intersections/{node}')
    async def intersection(request:Request,node:str):
        args=parameters(request.query_params.multi_items(),{'selectionToken','cursor'})
        selection=token(args.get('selectionToken'))
        cursor=token(args['cursor']) if 'cursor' in args else None
        return page_response(await execute(request,service.detail,node,selection,cursor,request.state.request_id))

    def readiness(request_id):
        deadline=time.monotonic()+2
        entries=[]
        authority_up=physical_up=True
        for key,entry in service.registry.entries.items():
            check_deadline(deadline)
            code=None
            try:
                entry.validate_authority()
                entry.qualification()
            except Exception:
                authority_up=False
                code='GOLD_AUTHORITY_UNAVAILABLE'
            check_deadline(deadline)
            try:
                with service.clients.borrow(entry) as client:
                    check_deadline(deadline)
                    from de.gold_serving.privileges import verify_read_only
                    verify_read_only(client,entry.target['database'])
                    check_deadline(deadline)
                    if not client.ping():
                        raise ConnectionError()
                    # SELECT schema inspection only; no physical metric scans.
                    for grain in ('direction','intersection','network'):
                        check_deadline(deadline)
                        result=client.query('SELECT result_id,row_key,row_hash,payload_json FROM '+entry.target['database']+
                                            '.gold_v1_'+grain+'_window LIMIT 0')
                        if (tuple(result.column_names)!=('result_id','row_key','row_hash','payload_json') or
                                tuple(t.name for t in result.column_types)!=('FixedString(64)','FixedString(64)','FixedString(64)','String')):
                            raise ValueError('Incompatible physical Gold schema')
            except QueryTimeout:
                raise
            except Exception:
                physical_up=False
                code=code or 'GOLD_CLICKHOUSE_UNAVAILABLE'
            entries.append(dict(runKey=key,ready=code is None,code=code))
        check_deadline(deadline)
        ready=authority_up and physical_up
        return dict(header(request_id),state='READY' if ready else 'NOT_READY',adapter='UP',
            authority='UP' if authority_up else 'DOWN',clickhouse='UP' if physical_up else 'DOWN',entries=entries,
            legacyMartReadiness='NOT_EVALUATED',physicalCoverage='NOT_EVALUATED')

    @app.get(PREFIX+'/ready')
    async def ready(request:Request):
        parameters(request.query_params.multi_items(),set())
        result=await execute(request,readiness,request.state.request_id,metadata=True)
        return JSONResponse(result,status_code=200 if result['state']=='READY' else 503)

    return app
