"""Historical equivalence reference, never an Analytics runtime requirement.

Spring owns the public Gold v1 request path. This process is available only to
explicit reference acceptance tools; ordinary startup must use Spring.
"""
import os
import logging

from de.gold_serving.app import create_app
from de.gold_serving.registry import Registry


def main():
    if os.environ.get('GOLD_SERVING_REFERENCE_ONLY')!='1':
        raise RuntimeError('Python Gold HTTP serving is retired. Start Spring with GOLD_SERVING_AUTHORITY_REGISTRY '
                           'and GOLD_SERVING_CURSOR_SIGNING_SECRET. Reference tests require explicit opt-in.')
    import uvicorn
    import psutil
    if psutil.virtual_memory().available<2_500_000_000:
        raise RuntimeError('Gold serving startup requires the approved 2.5 GB available-memory reserve')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(name)s %(message)s')
    registry=Registry(os.environ['GOLD_SERVING_REGISTRY_FILE'])
    app=create_app(registry,internal_token=os.environ['GOLD_SERVING_INTERNAL_TOKEN'],
                   cursor_key=os.environ['GOLD_SERVING_CURSOR_KEY'])
    uvicorn.run(app,host='127.0.0.1',port=18095,workers=1,access_log=False)


if __name__=='__main__':
    main()
