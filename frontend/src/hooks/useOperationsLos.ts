import {useResearchDataset} from '@/api/researchApi'
import {latestWindow,publishedLos,type LosReport} from '@/utils/operationsLos'
import {UI_PREVIEW_MODE} from '@/utils/uiPreviewMode'
import {useMemo} from 'react'
import type {Grade} from '@/utils/roadReadings'

// Same 07:30 demonstration as the dispatch preview. Never attach it to TraCI frames.
const sample:Record<string,[Grade,number,number,number,number]>={
  // grade, minutes, longest queue (m), cycles with residual queue out of five, km/h
  'A-East':['C',4,15,1,21], 'A-West':['B',6,0,0,29], 'A-South':['D',5,20,2,15],
  'B-East':['E',7,37,3,9], 'B-North':['C',6,14,1,23], 'B-South':['B',3,6,0,29],
  'C-North':['A',15,0,0,34], 'C-South':['D',6,25,2,12], 'C-East':['B',7,0,0,27], 'C-West':['C',8,14,1,20],
  'D-North':['E',9,88,4,8], 'D-East':['B',6,7,0,26], 'D-West':['A',8,0,0,32],
  'M-North':['D',7,41,2,13], 'M-South':['F',12,53,5,4], 'M-East':['C',4,12,1,22], 'M-West':['D',6,36,2,9],
}
export const previewLos:LosReport={preview:true,source:'Dữ liệu mẫu · 07:30',grades:Object.fromEntries(
  Object.entries(sample).map(([id,[grade,minutes,queue,residual,speed]])=>[id,{grade,minutes,queue,residual,speed}]))}

export function useOperationsLos(run=''):LosReport{
  const purpose='OPERATIONAL_60'
  const network=useResearchDataset(run,'network',{purpose})
  const window=useMemo(()=>latestWindow(network.data),[network.data])
  const lanes=useResearchDataset(run,'lanes',{purpose,startTime:window?.startTime,endTime:window?.endTime},
    !!window&&network.data?.publication.status==='PUBLISHED')
  return useMemo(()=>{
    if(!run&&UI_PREVIEW_MODE)return previewLos
    if(network.isError||lanes.isError)return {grades:{},source:'Không tải được LOS từ Gold'}
    if(network.isLoading||lanes.isLoading)return {grades:{},source:'Đang tải LOS…'}
    return publishedLos(run,network.data,lanes.data)
  },[run,network.data,lanes.data,network.isError,lanes.isError,network.isLoading,lanes.isLoading])
}

