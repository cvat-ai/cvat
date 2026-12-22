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
-- Reduced profiles can still enqueue incidental work, e.g. webhook deliveries.
-- Only discard jobs still on a queue with no configured consumer.
local disabled = {}
for i = 2, #ARGV do
    disabled[ARGV[i]] = true
end
local pending = {}
for _, key in ipairs(redis.call('KEYS', 'rq:queue:*')) do
    if not disabled[string.match(key, '^rq:queue:(.+)$')] then
        return key
    end
    for _, id in ipairs(redis.call('LRANGE', key, 0, -1)) do
        pending['rq:job:' .. id] = true
    end
end
-- RQ 1.16 uses an intermediate list only for single-queue workers.
-- After a multi-queue BLPOP the job stays queued until the worker starts it.
for _, key in ipairs(redis.call('KEYS', 'rq:job:*')) do
    if not pending[key] and redis.call('TYPE', key).ok == 'hash' and redis.call('HGET', key, 'status') == 'queued' then
        return key
    end
end

-- rq-scheduler holds this lock only during its enqueue cycle.
local scheduler_lock = 'rq:scheduler_lock'
if redis.call('EXISTS', scheduler_lock) == 1 then
    return scheduler_lock
end
-- RQScheduler fetches due retries before its enqueue pipeline removes them.
-- Only future entries are safe to discard. RQ uses whole UTC seconds.
local now = redis.call('TIME')[1]
for _, key in ipairs(redis.call('KEYS', 'rq:scheduled:*')) do
    if not disabled[string.match(key, '^rq:scheduled:(.+)$')] and redis.call('ZCOUNT', key, 0, now) > 0 then
        return key
    end
end

-- Match StartedJobRegistry's expiry range, after checking live workers.
local started = redis.call('KEYS', 'rq:wip:*')
for _, key in ipairs(started) do
    if redis.call('ZCARD', key) > redis.call('ZCOUNT', key, 0, now) then
        return key
    end
end
for _, key in ipairs(started) do
    redis.call('DEL', key)
end

-- syncperiodicjobs records the IDs of jobs owned by CVAT's scheduler.
local periodic = {}
for _, key in ipairs(redis.call('KEYS', 'cvat:utils:periodic-jobs:*')) do
    for _, id in ipairs(redis.call('SMEMBERS', key)) do
        periodic[id] = true
    end
end
for name in pairs(disabled) do
    redis.call('DEL', 'rq:queue:' .. name)
end
for key in pairs(pending) do
    if not periodic[string.sub(key, #'rq:job:' + 1)] then
        redis.call('DEL', key)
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
