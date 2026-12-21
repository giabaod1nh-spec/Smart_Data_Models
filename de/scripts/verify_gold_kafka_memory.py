"""Short concurrent Gold read and isolated Kafka produce/consume acceptance.

Uses a unique diagnostic topic without automatic message deletion. The topic is
retained because deleting a topic on a Windows Kafka bind mount can fail to
rename open log files and stop the broker. No traffic records or offsets change.
"""
import concurrent.futures
import json
import time
import uuid
from pathlib import Path
from urllib.request import urlopen

from confluent_kafka import Consumer, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic

from de.scripts.verify_gold_query_memory import query


def main():
    output = Path('D:/DO_AN_TTTN_v1/gold-memory-evidence-20261215/acceptance.json')
    topic = 'codex-gold-memory-check-' + uuid.uuid4().hex
    admin = AdminClient({'bootstrap.servers': 'localhost:29092', 'socket.timeout.ms': 8000})
    admin.create_topics([NewTopic(topic, 1, 1, config={'retention.ms':'-1','retention.bytes':'-1'})])[topic].result(15)
    result = dict(topic=topic, gold_queries=[], deliveries=[], metadata_seconds=[], health=[])
    consumer = None
    try:
        producer = Producer({'bootstrap.servers':'localhost:29092', 'acks':'all',
                             'enable.idempotence':True, 'delivery.timeout.ms':15000})
        def gold_read(label, sql):
            started = time.monotonic()
            rows, summary = query(sql, query_id='gold-memory-acceptance-' + label)
            return dict(name=label, seconds=round(time.monotonic()-started,3),
                        rows=len(rows.splitlines()), summary=summary)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(gold_read, 'publication',
                'SELECT simulation_run_id,result_id,publication_status,reason FROM smart_traffic.gold_analytics_publication_status_v1 ORDER BY simulation_run_id FORMAT JSONEachRow'),
                pool.submit(gold_read, 'metrics',
                "SELECT * FROM smart_traffic.gold_run_metrics WHERE simulation_run_id='668f45ab-c548-46af-91ab-3400190d0458' LIMIT 5 FORMAT JSONEachRow")]
            for index in range(10):
                started = time.monotonic()
                admin.list_topics(timeout=8)
                result['metadata_seconds'].append(round(time.monotonic()-started,3))
                started = time.monotonic()
                def delivered(error, message, index=index, started=started):
                    result['deliveries'].append(dict(index=index,error=str(error) if error else None,
                        seconds=round(time.monotonic()-started,3)))
                producer.produce(topic, key=str(index), value=f'gold-memory-check-{index}', on_delivery=delivered)
                assert producer.flush(15)==0
                time.sleep(1)
            for job in jobs:
                result['gold_queries'].append(job.result())
        consumer = Consumer({'bootstrap.servers':'localhost:29092',
            'group.id':'codex-memory-probe-'+uuid.uuid4().hex,'enable.auto.commit':False})
        consumer.assign([TopicPartition(topic,0,0)])
        messages=[]
        deadline=time.monotonic()+15
        while len(messages)<10 and time.monotonic()<deadline:
            msg=consumer.poll(1)
            if msg is not None:
                assert not msg.error(), msg.error()
                messages.append(msg.value().decode())
        result['consumed']=len(messages)
        assert set(messages)=={f'gold-memory-check-{i}' for i in range(10)}
        assert len(result['deliveries'])==10 and not any(row['error'] for row in result['deliveries'])
        health_deadline=time.monotonic()+45
        for port in (8095,8096,8097,8098):
            while True:
                with urlopen(f'http://localhost:{port}/health',timeout=8) as response:
                    health=json.load(response)
                if health.get('ready') or time.monotonic()>=health_deadline:
                    break
                time.sleep(1)
            assert health.get('ready') is True, (port,health)
            result['health'].append(dict(port=port,ready=True,state=health.get('state',health.get('status')),
                progress=health.get('progress')))
        result['passed']=True
    finally:
        if consumer is not None:
            consumer.close()
        result['diagnostic_topic_retained']=True
        output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
