package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import java.util.*;
import org.springframework.util.MultiValueMap;

public record GoldSelector(String runKey,int duration,String mode,Long selectedStart,String range,
        Long from,Long to,int pageSize,String publicationToken) {
    public static final long MAX_SECONDS=9007199254L;
    public static GoldSelector parse(MultiValueMap<String,String> params,boolean publication) {
        var allowed=new HashSet<>(Set.of("runKey","duration","mode","selectedStartSec","range","fromSec","toSec"));
        if(!publication) allowed.addAll(Set.of("pageSize","publicationToken"));
        params.forEach((k,v)->{if(!allowed.contains(k)||v.size()!=1) throw invalid("INVALID_QUERY");});
        String key=params.getFirst("runKey");
        if(key==null||!key.matches("[0-9a-f]{64}")) throw invalid("INVALID_RUN_KEY");
        long requestedDuration=integer(params.getFirst("duration"),0,MAX_SECONDS);
        if(requestedDuration!=60&&requestedDuration!=300) throw new GoldServingFailure(422,"UNSUPPORTED_DURATION");
        int duration=(int)requestedDuration;
        String mode=Optional.ofNullable(params.getFirst("mode")).orElse("FOLLOW_LATEST");
        if(!Set.of("FOLLOW_LATEST","HISTORICAL").contains(mode)||params.containsKey("selectedStartSec")!=mode.equals("HISTORICAL"))
            throw invalid("INVALID_QUERY");
        Long selected=params.containsKey("selectedStartSec")?integer(params.getFirst("selectedStartSec"),0,MAX_SECONDS):null;
        String range=Optional.ofNullable(params.getFirst("range")).orElse("LAST_15M");
        if(!Set.of("LAST_5M","LAST_15M","LAST_30M","CUSTOM","FULL_RUN").contains(range)) throw invalid("INVALID_RANGE");
        boolean custom=range.equals("CUSTOM");
        if(params.containsKey("fromSec")!=custom||params.containsKey("toSec")!=custom) throw invalid("INVALID_RANGE");
        Long from=custom?integer(params.getFirst("fromSec"),0,MAX_SECONDS):null;
        Long to=custom?integer(params.getFirst("toSec"),0,MAX_SECONDS):null;
        for(Long n:Arrays.asList(selected,from,to)) if(n!=null&&n%duration!=0) throw invalid("INVALID_RANGE");
        if(selected!=null&&selected+duration>MAX_SECONDS||custom&&from>=to) throw invalid("INVALID_RANGE");
        int size=(int)integer(Optional.ofNullable(params.getFirst("pageSize")).orElse("12"),1,12);
        String condition=params.getFirst("publicationToken");
        if(condition!=null&&!condition.matches("[A-Za-z0-9_.-]{1,2048}")) throw invalid("INVALID_CURSOR");
        return new GoldSelector(key,duration,mode,selected,range,from,to,size,condition);
    }
    public record Resolved(String runKey,int duration,long selected,long from,long to,String mode) {
        public List<Long> starts() {
            var starts=new TreeSet<Long>();
            for(long t=from;t<to;t+=duration) starts.add(t);
            starts.add(selected); if(selected>=duration) starts.add(selected-duration);
            return List.copyOf(starts);
        }
    }
    public Resolved resolve(Long latest,long first,long horizon,long firstInterval) {
        Long chosen=mode.equals("HISTORICAL")?selectedStart:latest;
        if(chosen!=null&&(chosen<firstInterval||chosen>=horizon)) throw new GoldServingFailure(404,"WINDOW_NOT_FOUND");
        if(chosen==null){
            if(range.equals("CUSTOM")){
                if(from<firstInterval||to>horizon)throw new GoldServingFailure(422,"RANGE_OUTSIDE_RUN");
                if((to-from)/duration>120)throw new GoldServingFailure(422,"RANGE_TOO_LARGE");
            }
            return null;
        }
        long end=range.equals("CUSTOM")?to:chosen+duration;
        long start=switch(range) {
            case "CUSTOM" -> from;
            case "FULL_RUN" -> first;
            default -> Math.max(first,end-(range.equals("LAST_5M")?300:range.equals("LAST_15M")?900:1800));
        };
        if(start>=end) start=chosen;
        if(start<firstInterval||end>horizon) throw new GoldServingFailure(422,"RANGE_OUTSIDE_RUN");
        if((end-start)/duration>120) throw new GoldServingFailure(422,"RANGE_TOO_LARGE");
        return new Resolved(runKey,duration,chosen,start,end,mode);
    }
    private static long integer(String value,long minimum,long maximum) {
        if(value==null||!value.matches("0|[1-9][0-9]{0,15}")) throw invalid("INVALID_QUERY");
        try {long n=Long.parseLong(value);if(n<minimum||n>maximum) throw invalid("INVALID_QUERY");return n;}
        catch(NumberFormatException e) {throw invalid("INVALID_QUERY");}
    }
    private static GoldServingFailure invalid(String code){return new GoldServingFailure(400,code);}
}
