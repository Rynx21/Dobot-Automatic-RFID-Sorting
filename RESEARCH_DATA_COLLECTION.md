# Phase 6 Research Data Collection

Phase 6 provides supervised physical trial collection and reporting. Simulated events never contribute to physical research metrics or physical exports.

## Start a trial session

On the PC:

1. Open `Research Trials`.
2. Enter a descriptive batch name.
3. Enter the planned physical trial count.
4. Record hardware/setup notes.
5. Start the session.

Complete the session after the planned batch.

## Physical metric definitions

- **Trial count:** Physical sorting events in the database.
- **Correct count:** Successful events matching VIP→RIGHT or Standard→LEFT.
- **Sorting accuracy:** Correct count divided by physical trial count.
- **Success rate:** Successful outcomes divided by physical trial count.
- **Failed/fallback rate:** Failed or fallback outcomes divided by physical trial count.
- **Mean cycle time:** Arithmetic mean of recorded physical cycle times.
- **Standard deviation:** Sample standard deviation of physical cycle times.
- **Cycle range:** Minimum and maximum physical cycle times.
- **Percentage difference:** Absolute difference divided by the mean of two values, expressed as percent.

## Export

Available exports:

- `/research/export/physical.csv`
- `/research/export/summary.csv`
- `/export/csv` for all sources

The physical CSV and summary exports include only `data_source=physical` records. The all-sources CSV is suitable for audit but must not be used as physical findings without filtering.

## Charts

The chart generator creates PNG files in:

```text
smart_rfid_pc/research_reports/
```

Charts:

- Physical outcomes
- Physical cycle times and mean line

## Data integrity rules

- Each event uses a unique `event_uuid`.
- Duplicate network delivery is rejected.
- Physical data remains separately labeled.
- Simulation data is never relabeled as physical.
- An empty or failed RFID read must remain failed or fallback.
- Trial counts must be manually compared with physical logs.
- Results must include sample size and environmental conditions.

## Publication limitations

Before publication:

- Verify the calibrated coordinate log.
- Verify that RFID and Dobot hardware operated as documented.
- Record reader model, tag batch, box size, drop height, and robot firmware.
- Export only supervised physical trials.
- Include total, successful, failed, and fallback counts.
- Include mean, sample standard deviation, and unit for cycle time.
