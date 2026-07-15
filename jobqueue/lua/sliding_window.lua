-- Sliding-window rate limiter, atomic via Lua so the check-and-increment
-- can't race between two workers pulling from the same queue at once.
--
-- KEYS[1] = the sorted-set key for this limiter (e.g. "ratelimit:email_send")
-- ARGV[1] = current unix timestamp in milliseconds
-- ARGV[2] = window size in milliseconds (60000 for a 1-minute window)
-- ARGV[3] = max requests allowed in the window
-- ARGV[4] = unique member id for this attempt (uuid), so retries don't collide
--
-- returns 1 if allowed (and records the attempt), 0 if the caller should back off

local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

-- drop anything older than the window - this is what makes it "sliding"
-- rather than a fixed bucket that resets on the clock
redis.call("ZREMRANGEBYSCORE", key, 0, now - window)

local count = redis.call("ZCARD", key)

if count < limit then
    redis.call("ZADD", key, now, member)
    -- TTL a little past the window so an idle key doesn't sit around forever
    redis.call("PEXPIRE", key, window + 1000)
    return 1
else
    return 0
end
