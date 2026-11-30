"""Compile the frozen TypeScript DTO notation to separate OpenAPI 3.1 schemas.

No network or runtime data is used. Unsupported notation is an error, so a
documentation change cannot silently weaken the generated contract.
"""
import copy
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


class Types:
    def __init__(self, text):
        self.tokens = re.findall(r'"[^"\\]*(?:\\.[^"\\]*)*"|[A-Za-z_][A-Za-z_0-9]*|\d+(?:\.\d+)?|[^\s]', text)
        self.pos = 0

    def take(self, expected=None):
        value = self.tokens[self.pos]
        if expected is not None and value != expected:
            raise ValueError(f"Expected {expected}, got {value}")
        self.pos += 1
        return value

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def expression(self):
        values = [self.intersection()]
        while self.peek() == '|':
            self.take('|')
            values.append(self.intersection())
        return values[0] if len(values) == 1 else {'anyOf': values}

    def intersection(self):
        values = [self.atom()]
        while self.peek() == '&':
            self.take('&')
            values.append(self.atom())
        return values[0] if len(values) == 1 else {'allOf': values}

    def atom(self):
        token = self.take()
        if token == '{':
            props, required = {}, []
            while self.peek() != '}':
                name = self.take()
                optional = self.peek() == '?'
                if optional:
                    self.take('?')
                self.take(':')
                props[name] = self.expression()
                if not optional:
                    required.append(name)
                if self.peek() in (';', ','):
                    self.take()
            self.take('}')
            value = {'type': 'object', 'properties': props, 'required': required}
        elif token == 'Array':
            self.take('<')
            value = {'type': 'array', 'items': self.expression()}
            self.take('>')
        elif token == 'Record':
            self.take('<')
            self.take('string')
            self.take(',')
            value = {'type': 'object', 'additionalProperties': self.expression()}
            self.take('>')
        elif token in ('string', 'number', 'boolean', 'null'):
            value = {'type': token}
        elif token.startswith('"'):
            value = {'const': json.loads(token)}
        elif token[0].isdigit():
            value = {'const': json.loads(token)}
        else:
            value = {'$ref': '#/components/schemas/' + token}
        while self.peek() == '[':
            self.take('[')
            self.take(']')
            value = {'type': 'array', 'items': value}
        return value

    def declarations(self):
        schemas = {}
        while self.peek():
            self.take('type')
            name = self.take()
            self.take('=')
            schemas[name] = self.expression()
            self.take(';')
        return schemas


def documents():
    text = (ROOT / 'docs/DEv1/phase-4/phase4b-stage-b/api-contract.md').read_text(encoding='utf-8')
    declarations = '\n'.join(re.findall(r'```typescript\s*(.*?)```', text, re.S))
    schemas = Types(declarations).declarations()
    schemas['SelectionState'] = {'enum': ['AVAILABLE', 'REPROCESSING', 'NO_PUBLISHED_RESULT']}
    schemas['WindowState'] = {'enum': ['PUBLISHED', 'REPROCESSING', 'PROCESSING', 'WAITING', 'MISSING_WINDOW',
        'CONFLICTED_WINDOW', 'TERMINAL_PARTIAL', 'PARTIAL_BOUNDARY', 'OUTSIDE_RUN', 'UNSUPPORTED_SCHEDULE']}
    schemas.update(Types('''
        type Readiness = Header & {state:"READY"|"NOT_READY";adapter:"UP"|"DOWN";
          authority:"UP"|"DOWN"|"DEGRADED";clickhouse:"UP"|"DOWN"|"DEGRADED";
          entries:Array<{runKey:string|null;ready:boolean;code:string|null}>;
          legacyMartReadiness:"NOT_EVALUATED";physicalCoverage:"NOT_EVALUATED"};
        type Health = Header & {state:"UP"};
        type Error = {status:number;data:null;message:string;
          error:{code:string;requestId:string;retryable:boolean;details:Record<string,string|number|boolean|null>}};
        type DirectionDetail = {directionId:string;metrics:{movingSpeed:Metric;stoppedRatio:Metric;
          observedLoad:Metric;queueMean:Metric;queueP95:Metric;queueMax:Metric;occupancyMean:Metric;
          pressureScore:Metric};isWorstPressure:boolean|null;isWorstQueue:boolean|null};
        type IntersectionDetailPage = Header & {run:RunIdentity;duration:60|300;selected:TimelineWindow|null;
          definition:DefinitionIdentity;selectionToken:string;selectionFence:string;intersectionId:string;
          directions:string[];selectedDirections:DirectionDetail[];
          analysis:{fromSec:number|null;toSec:number|null;expectedWindows:number;pageOffset:number;
            pageSize:number;returnedWindows:number;pageComplete:boolean;nextCursor:string|null};
          timeline:TimelineWindow[];trends:DetailTrendSeries[];context:Context};
    ''').declarations())
    schemas['DetailTrendSeries'] = copy.deepcopy(schemas['TrendSeries'])
    schemas['DetailTrendSeries']['properties']['metricKey']['anyOf'] += [{'const':'queueMean'}, {'const':'queueMax'}]
    paths = {'/runs': 'RunPage', '/runs/{runKey}': 'RunDetail', '/publication': 'Publication',
             '/overview': 'OverviewPage', '/intersections/{intersectionId}': 'IntersectionDetailPage',
             '/readiness': 'Readiness'}
    for internal in (False, True):
        local_paths = dict(paths)
        if internal:
            local_paths['/ready'] = local_paths.pop('/readiness')
            local_paths['/health'] = 'Health'
        doc = {'openapi': '3.1.0', 'info': {'title': 'Gold Serving ' + ('Internal' if internal else 'Public'),
              'version': 'gold-serving-v1'}, 'servers': [{'url': 'http://127.0.0.1:' + ('18095/internal/gold/v1' if internal else '8081/api/analytics/v1')}],
              'security': [{'internalBearer' if internal else 'adminSession': []}], 'paths': {},
              'components': {'schemas': copy.deepcopy(schemas), 'securitySchemes': {}}}
        doc['components']['securitySchemes'] = ({'internalBearer': {'type': 'http', 'scheme': 'bearer'}} if internal else
            {'adminSession': {'type': 'apiKey', 'in': 'cookie', 'name': 'JSESSIONID', 'description': 'Existing ADMIN HttpSession'}})
        for path, typename in local_paths.items():
            data = {'$ref': '#/components/schemas/' + typename}
            schema = data if internal else {'type': 'object', 'required': ['status', 'data', 'message'],
                'properties': {'status': {'const': 200}, 'data': data, 'message': {'const': 'Success'}}}
            responses = {'200': {'description': 'Verified success or explicit domain state',
                         'content': {'application/json': {'schema': schema}}}}
            for status in (400, 401, 403, 404, 409, 410, 422, 429, 502, 503, 504, 500):
                responses[str(status)] = {'description': 'Typed failure; no partial success', 'content': {
                    'application/json': {'schema': {'$ref': '#/components/schemas/Error'}}}}
            if path == '/publication':
                responses['304'] = {'description': 'Fresh SQLite authority check and identical metadata ETag; empty body'}
            if path in ('/ready','/readiness'):
                responses['503'] = copy.deepcopy(responses['200'])
                responses['503']['description'] = 'Dependency readiness is NOT_READY; no physical coverage claim'
                if not internal:
                    responses['503']['content']['application/json']['schema']['properties']['status'] = {'const':503}
                    responses['503']['content']['application/json']['schema']['properties']['message'] = {'type':'string'}
            params = []
            if '{' in path:
                name = 'runKey' if '{runKey}' in path else 'intersectionId'
                params.append({'name': name, 'in': 'path', 'required': True, 'schema': {'type': 'string'}})
            names = (['limit', 'cursor'] if path == '/runs' else
                     ['selectionToken', 'cursor'] if path.startswith('/intersections') else
                     ['runKey', 'duration', 'mode', 'selectedStartSec', 'range', 'fromSec', 'toSec']
                     if path in ('/overview', '/publication') else [])
            if path == '/overview':
                names += ['pageSize', 'publicationToken', 'cursor']
            for name in names:
                numeric = name in ('limit', 'duration', 'selectedStartSec', 'fromSec', 'toSec', 'pageSize')
                spec = {'type': 'integer' if numeric else 'string'}
                if name == 'runKey':
                    spec['pattern'] = '^[0-9a-f]{64}$'
                if name == 'duration':
                    spec['enum'] = [60, 300]
                if name == 'mode':
                    spec.update(enum=['FOLLOW_LATEST','HISTORICAL'],default='FOLLOW_LATEST')
                if name == 'range':
                    spec.update(enum=['LAST_5M','LAST_15M','LAST_30M','CUSTOM','FULL_RUN'],default='LAST_15M')
                if name in ('limit','pageSize'):
                    spec.update(minimum=1,maximum=25 if name=='limit' else 12,default=10 if name=='limit' else 12)
                if name in ('selectedStartSec','fromSec','toSec'):
                    spec.update(minimum=0,maximum=9007199254)
                if name in ('cursor','selectionToken','publicationToken'):
                    spec.update(maxLength=2048,pattern='^[A-Za-z0-9_.-]+$')
                params.append({'name': name, 'in': 'query', 'required': path=='/publication' and name in ('runKey','duration')
                    or path.startswith('/intersections') and name=='selectionToken', 'schema': spec})
            if path == '/publication':
                params.append({'name': 'If-None-Match', 'in': 'header', 'schema': {'type': 'string'}})
            doc['paths'][path] = {'get': {'parameters': params, 'responses': responses,
                'description': 'Selector exclusivity and aligned range constraints are normative in api-contract.md.'}}
            if path in ('/overview','/publication'):
                doc['paths'][path]['get']['x-query-constraints']={
                    'rejectUnknownAndDuplicateParameters':True,'requiredWithoutCursor':['runKey','duration'],
                    'cursorExclusive':path=='/overview','historicalRequires':['selectedStartSec'],
                    'followLatestForbids':['selectedStartSec'],'customRequires':['fromSec','toSec'],
                    'nonCustomForbids':['fromSec','toSec'],'alignedToDuration':['selectedStartSec','fromSec','toSec'],
                    'maximumAnalysisWindows':120,'integerWireSyntax':'0|[1-9][0-9]{0,15}'}
        yield internal, doc


if __name__ == '__main__':
    for internal, doc in documents():
        name = 'gold-serving-' + ('internal-' if internal else 'api-') + 'v1.openapi.yaml'
        # JSON is a YAML 1.2 subset, avoiding emitter-dependent schema coercion.
        (ROOT / 'contracts' / name).write_text(json.dumps(doc, indent=2) + '\n', encoding='utf-8')
