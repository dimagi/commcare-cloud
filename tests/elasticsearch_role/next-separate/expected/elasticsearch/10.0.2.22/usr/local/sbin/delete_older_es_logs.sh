#!/bin/bash
DAYS_TO_RETAIN_LOGS=$1
# Remove old logs
find /opt/data/elasticsearch-6.8.23/logs -mtime "+${DAYS_TO_RETAIN_LOGS}" -name "prodtestes.log.*" -delete
# Remove old slowlogs
find /opt/data/elasticsearch-6.8.23/logs -mtime "+${DAYS_TO_RETAIN_LOGS}" -name "prodtestes_index_search_slowlog.log.*" -delete
find /opt/data/elasticsearch-6.8.23/logs -mtime "+${DAYS_TO_RETAIN_LOGS}" -name "prodtestes_index_indexing_slowlog.log.*" -delete
# Compress slowlogs if file size is bigger than 2GB
LC_ALL=C find /opt/data/elasticsearch-6.8.23/logs ! -name *.gz -type f -size +"$((2000*1024*1024))c" -mmin +5 -exec sh -c 'f="{}"; mv -- "$f" "${f}_$(date +%Y%m%d_%H%M%S)"' \; 
LC_ALL=C find /opt/data/elasticsearch-6.8.23/logs ! -name *.gz -type f -size +"$((2000*1024*1024))c" -mmin +5 -exec gzip {} +
#Delete log files if disk usages cross 85% levels
# find the percentage used of the partition
PARTITION_USAGE_PERCENT="$(df -h /opt/data/elasticsearch-6.8.23 | awk '{print $5}'|tail -1| sed s/%//g)"

# if partition too full...
if [ "$PARTITION_USAGE_PERCENT" -gt 85 ]; then
    # run command to delete extra files
    find /opt/data/elasticsearch-6.8.23/logs -type f -mmin +15 -name "prodtestes.log.*" -delete 
    find /opt/data/elasticsearch-6.8.23/logs -type f -mmin +15 -name "prodtestes_index_search_slowlog.log.*" -delete 
    find /opt/data/elasticsearch-6.8.23/logs -type f -mmin +15 -name "prodtestes_index_indexing_slowlog.log.*" -delete 
fi
