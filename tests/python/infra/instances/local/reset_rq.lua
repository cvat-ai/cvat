-- Copyright (C) CVAT.ai Corporation
--
-- SPDX-License-Identifier: MIT

-- The test Redis is dedicated to this stack. Inspect and reset it in one
-- atomic operation so workers cannot dequeue a job during the sweep.
for _, worker in ipairs(redis.call('SMEMBERS', 'rq:workers')) do
    if redis.call('HGET', worker, 'state') == 'busy' or redis.call('HEXISTS', worker, 'current_job') == 1 then
        return worker
    end
end
-- RQ 1.16 includes jobs in transit in rq:queue:<name>:intermediate.
for _, pattern in ipairs({'rq:queue:*', 'rq:wip:*'}) do
    local active = redis.call('KEYS', pattern)
    if #active > 0 then
        return active[1]
    end
end

-- syncperiodicjobs records the IDs of jobs owned by CVAT's scheduler.
local periodic = {}
for _, key in ipairs(redis.call('KEYS', 'cvat:utils:periodic-jobs:*')) do
    for _, id in ipairs(redis.call('SMEMBERS', key)) do
        periodic[id] = true
    end
end
local scheduler = 'rq:scheduler:scheduled_jobs'
local function discard_test_jobs(registry)
    for _, id in ipairs(redis.call('ZRANGE', registry, 0, -1)) do
        if not periodic[id] then
            redis.call('ZREM', registry, id)
            redis.call('DEL', 'rq:job:' .. id)
        end
    end
end

discard_test_jobs(scheduler)
if ARGV[1] == '0' then
    -- Prevent delayed retries and deferred dependencies crossing a DB reset.
    for _, pattern in ipairs({'rq:scheduled:*', 'rq:deferred:*'}) do
        for _, key in ipairs(redis.call('KEYS', pattern)) do
            discard_test_jobs(key)
        end
    end
    return
end

local prefixes = {
    'rq:worker:', 'rq:workers:', 'rq:queues:', 'rq:scheduler_instance:', 'rq:scheduler-lock:',
    'cvat:applied_migration:', 'cvat:utils:periodic-jobs:'
}
local function keep(key)
    if key == 'rq:workers' or key == 'rq:queues' or key == scheduler or key == 'cvat:applied_migrations' then
        return true
    end
    for _, prefix in ipairs(prefixes) do
        if string.sub(key, 1, #prefix) == prefix then
            return true
        end
    end
    return periodic[string.match(key, '^rq:job:(.+)$')]
end

for _, key in ipairs(redis.call('KEYS', '*')) do
    if not keep(key) then
        redis.call('DEL', key)
    end
end
