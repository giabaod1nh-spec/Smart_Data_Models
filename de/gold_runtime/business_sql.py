"""Bounded Gold arithmetic executed in ClickHouse on a pinned temporary input.

Python decodes typed result rows and applies only the explicitly pinned Decimal
Pressure compatibility policy. It never reduces general numerical KPI samples.
"""

from dataclasses import fields
from math import isfinite

from de.gold.business import Metric, Row, WindowResult
from de.gold_runtime.business_publication import DivergentResult


def direction_statistics_sql():
    # Each fold sorts by the unique sealed due tick, irrespective of part/read order.
    def fold(value, valid):
        return (f"arrayFold((a,x)->a+x.2,arraySort(groupArrayIf("
                f"tuple(due_us,toFloat64({value})),{valid})),toFloat64(0))")
    return f"""CREATE TEMPORARY TABLE tmp_direction_stats ENGINE=Memory AS
    SELECT intersection_id,direction_id,count() AS expected,
      countIf(load_ok) AS load_valid,sumIf(vehicle,load_ok) AS vehicles,
      countIf(ratio_ok) AS ratio_valid,sumIf(vehicle,ratio_ok) AS ratio_vehicles,
      sumIf(stopped,ratio_ok) AS stopped,
      countIf(speed_ok) AS speed_valid,sumIf(moving,speed_ok) AS moving,
      {fold('speed*toFloat64(moving)', 'speed_ok')} AS weighted,
      countIf(queue_ok) AS queue_valid,{fold('queue', 'queue_ok')} AS queue_sum,
      maxIf(queue,queue_ok) AS queue_max,
      arrayElement(arraySort(groupArrayIf(queue,queue_ok)),
                   intDiv(95*countIf(queue_ok)+99,100)) AS queue_p95,
      countIf(occupancy_ok) AS occupancy_valid,{fold('occupancy', 'occupancy_ok')} AS occupancy_sum,
      countIf(ratio_ok AND occupancy_ok) AS joint
    FROM (
      SELECT *,ratio_ok AND (moving=0 OR isNotNull(moving_speed_kmh)) AS speed_ok,
             ifNull(moving_speed_kmh,toFloat64(0)) AS speed,
             ifNull(queue_value_m,toFloat64(0)) AS queue,
             ifNull(occupancy_value_pct,toFloat64(0)) AS occupancy
      FROM (
        SELECT *,toUInt64(greatest(toInt64(vehicle)-toInt64(stopped),toInt64(0))) AS moving
        FROM (
          SELECT *,toUInt64(ifNull(vehicle_count,0)) AS vehicle,
            toUInt64(ifNull(stopped_count,0)) AS stopped,
            claim_eligible=1 AND isNotNull(vehicle_count) AS load_ok,
            claim_eligible=1 AND isNotNull(vehicle_count) AND isNotNull(stopped_count)
              AND ifNull(stopped_count,0)<=ifNull(vehicle_count,0) AS ratio_ok,
            queue_eligible=1 AND isNotNull(queue_value_m) AS queue_ok,
            occupancy_eligible=1 AND isNotNull(occupancy_value_pct) AS occupancy_ok
          FROM tmp_window_rows
        )
      )
    ) GROUP BY intersection_id,direction_id"""


def gold_rows_sql():
    """Direction, intersection and network metrics from reusable sufficient stats."""
    integers = ('expected','load_valid','vehicles','ratio_valid','ratio_vehicles','stopped',
                'speed_valid','moving','queue_valid','occupancy_valid','joint')
    sums = ','.join(f'sum({name}) AS {name}' for name in integers)
    # Every rollup uses the same lexicographically ordered direction sequence.
    floats = ','.join(
        f'arrayFold((a,x)->a+x.3,arraySort(groupArray(tuple(intersection_id,direction_id,{name}))),'
        f'toFloat64(0)) AS {name}' for name in ('weighted','queue_sum','occupancy_sum'))
    base = ','.join((*integers,'weighted','queue_sum','occupancy_sum','queue_max','queue_p95'))
    stats = f"""
      SELECT 'direction' AS grain,intersection_id,direction_id,{base},
        tuple(intersection_id,direction_id) AS worst FROM tmp_direction_stats
      UNION ALL
      SELECT 'intersection',intersection_id,'',{sums},{floats},max(queue_max),max(queue_p95),
        argMin(tuple(intersection_id,direction_id),tuple(-queue_p95,intersection_id,direction_id))
      FROM tmp_direction_stats GROUP BY intersection_id
      UNION ALL
      SELECT 'network','','',{sums},{floats},max(queue_max),max(queue_p95),
        argMin(tuple(intersection_id,direction_id),tuple(-queue_p95,intersection_id,direction_id))
      FROM tmp_direction_stats
    """
    def metric(numerator, denominator, valid):
        # A safe denominator is evaluated even when the branch is not selected.
        return (f"tuple(if({valid}!=expected OR {denominator}=0,NULL,"
                f"toFloat64({numerator})/greatest(toFloat64({denominator}),toFloat64(1))),"
                f"expected,{valid},if({valid}!=expected,'UNAVAILABLE',"
                f"if({denominator}=0,'NOT_APPLICABLE','OK')))")
    return f"""SELECT grain,intersection_id,direction_id,
      {metric('weighted','moving','speed_valid')} AS moving_speed,
      {metric('100*stopped','ratio_vehicles','ratio_valid')} AS stopped_ratio,
      {metric('vehicles','{slots:UInt16}','load_valid')} AS observed_load,
      {metric('queue_sum','{slots:UInt16}','queue_valid')} AS queue_mean,
      tuple(if(queue_valid=expected,queue_max,NULL),expected,queue_valid,
            if(queue_valid=expected,'OK','UNAVAILABLE')) AS queue_max,
      tuple(if(queue_valid=expected,queue_p95,NULL),expected,queue_valid,
            if(queue_valid=expected,'OK','UNAVAILABLE')) AS queue_p95,
      if(queue_valid=expected,[worst.1,worst.2],[]) AS worst_queue_direction,
      weighted AS weighted_speed,moving AS moving_count,stopped AS stopped_count,
      ratio_vehicles AS ratio_vehicle_count,vehicles AS load_vehicle_count,
      {{slots:UInt16}} AS time_slots,queue_sum,
      {metric('occupancy_sum','{slots:UInt16}','occupancy_valid')} AS occupancy_mean,
      occupancy_sum,joint AS pressure_joint_count
    FROM ({stats}) ORDER BY intersection_id,grain,direction_id"""


def compute_snapshot(client, value, definition_set):
    """Consumes already selected/validated tmp_window_rows; returns bounded DTOs."""
    client.command(direction_statistics_sql())
    result = client.query(gold_rows_sql(),parameters={'slots':len(value['slots'])})
    expected = {('direction',n,d) for n,ds in value['population'] for d in ds}
    expected |= {('intersection',n,None) for n,_ in value['population']} | {('network',None,None)}
    names = [field.name for field in fields(Row)]
    rows = {}
    for physical in result.result_rows:
        record = dict(zip(result.column_names,physical))
        record['intersection'] = record.pop('intersection_id') or None
        record['direction'] = record.pop('direction_id') or None
        key = record['grain'],record['intersection'],record['direction']
        record['worst_queue_direction'] = tuple(record['worst_queue_direction']) or None
        if key not in expected or key in rows:
            raise DivergentResult('SQL Gold output key population differs')
        if record['worst_queue_direction'] is not None and ('direction',*record['worst_queue_direction']) not in expected:
            raise DivergentResult('SQL worst direction is outside the sealed topology')
        for statistic in ('moving_count','stopped_count','ratio_vehicle_count','load_vehicle_count','time_slots'):
            if type(record[statistic]) is not int or not 0<=record[statistic]<=2**53-1:
                raise DivergentResult('SQL integer sufficient statistic is outside the canonical domain')
        if (record['moving_count']+record['stopped_count']>record['ratio_vehicle_count']
                or record['ratio_vehicle_count']>record['load_vehicle_count']
                or not isfinite(record['weighted_speed']) or record['weighted_speed']<0):
            raise DivergentResult('SQL sufficient statistics are incoherent')
        for metric in ('moving_speed','stopped_ratio','observed_load','queue_mean','queue_max','queue_p95','occupancy_mean'):
            record[metric] = Metric(*record[metric])
            item=record[metric]
            directions=(1 if key[0]=='direction' else next(len(ds) for n,ds in value['population'] if n==key[1])
                        if key[0]=='intersection' else sum(len(ds) for _,ds in value['population']))
            if (item.expected!=len(value['slots'])*directions or type(item.valid) is not int
                    or not 0<=item.valid<=item.expected or item.status not in ('OK','UNAVAILABLE','NOT_APPLICABLE')
                    or (item.status=='OK')!=(item.value is not None)
                    or (item.value is not None and (not isfinite(item.value) or item.value<0))
                    or (item.status=='UNAVAILABLE')!=(item.valid!=item.expected)):
                raise DivergentResult('SQL metric counts, status or finite numeric representation differ')
        if record['grain'] != 'direction':
            for name in ('queue_mean','queue_max','queue_sum','occupancy_mean','occupancy_sum','pressure_joint_count'):
                record[name] = None
        elif record['queue_p95'].status != 'OK':
            record['queue_sum'] = None
        rows[key] = Row(**{name: record[name] for name in names})
    if rows.keys() != expected:
        raise DivergentResult('SQL Gold output has missing keys')
    ordered = []
    for node,dirs in sorted(value['population']):
        ordered.extend(rows['direction',node,d] for d in sorted(dirs))
        ordered.append(rows['intersection',node,None])
    ordered.append(rows['network',None,None])
    return WindowResult(value['start'],value['duration'],tuple(tuple(s) for s in value['verified_input']['attestations']['slot_states']),
                        tuple(ordered),definition_set)
