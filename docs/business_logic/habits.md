# Habits

### Description

Things to do (or avoid) a number of times per day, week or month. Each habit has a frequency that
groups its logs into periods and optional targets that decide whether a period is met; streaks
count consecutive met periods.

### Business Rules

**Source**
- `manual`: logged through the habit, one value per day; logging again replaces it.
- `weight` and `workouts`: the habit linked in the [fitness settings](../api/fitness.md#settings).
  They follow every weigh-in and session, those from before the link included, and logging them
  writes to fitness, so either side can be used.
- Values logged by hand before linking are kept: they do not count while linked, and count again
  once unlinked.

**Periods and targets**
- Days, weeks from Monday, and calendar months, in the service's zone. A period's value is the sum
  of its logs; a day without a log is 0.
- `target_min` and/or `target_max` bound that value. With neither, streaks stay at 0.

**Weight**
- It is a metric, not a count: a period's value is its last weigh-in in kilos, and a period without
  one keeps the previous value. Periods start with the first weigh-in.
- The running period is judged like the rest: outside the target, the streak is 0.

**Streaks**
- Computed on every read from the logs; nothing is stored.
- They count from the day the habit was created, or from its first log if that is earlier, so a
  `target_max = 0` habit counts every clean day.
- The running period adds one once met. While it can still be met it does not break the streak;
  going over `target_max` does, at once.

**History**
- At the habit's own frequency or a finer one: the sum of each period, zeros included, from the
  first period tracked up to today.
- At a coarser one: the average of the habit's own periods, so a daily habit seen by month reads
  per day.
- `weight`: the last weigh-in of each period, leaving out periods without one.

### Decisions / Why

- **The link lives in fitness**, next to the linked task, so a habit is created like any other and
  the user chooses what follows it.
- **Streaks are not stored**: a stored streak only changed when something was logged, so it stayed
  up after days without logs.
- **Weight carries over**: the target is to be under (or over) a weight, so it holds until a
  weigh-in says otherwise.
