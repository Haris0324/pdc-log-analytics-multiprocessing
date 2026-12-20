# Appendix A — Design note

## Design

The input is UTF-8 TSV with UTC timestamp, client ID, page, HTTP status and integer response time in milliseconds. Invalid field counts, invalid dates, invalid UTF-8, nonnumeric values and out-of-range statuses are counted and skipped. Statuses of 400 or higher count as errors. The report ranks pages by requests, clients by requests and endpoints by mean response time. Ties use the name in ascending order. Client first and last times use minimum and maximum timestamps.

Each task owns the lines whose first byte lies in its half-open byte range. A worker checks the byte immediately before its start and skips a partial first line when needed. It reads past the end to finish its last owned line. This also handles CRLF, UTF-8 characters split across ranges and a final line without a newline. Workers open the file independently and return counts, timestamp bounds and integer response-time sums. The parent merges these associative summaries and sorts the final report. Exact ratios are retained as numerator/denominator strings, so floating-point rounding cannot alter rankings.

## Choices and measurements

The serial implementation uses the same parser and bounded reads. The process implementation uses the portable spawn start method. Unordered results can be merged immediately because the aggregation is order independent. A line-based producer was rejected because it would send raw lines through the parent and add serialization and memory costs. Threads were also tested and were slower for this Python parsing workload.

On the recorded Ryzen 5 7430U machine (6 physical cores, 12 logical CPUs, 7.41 GiB RAM), the median of five million-line runs was 2.693 s serial and 1.329 s with four processes, a 2.03× speed-up and 50.6% efficiency. Ordered map took 1.434 s and four threads took 2.956 s. At 100,000 lines with 4 MiB chunks, process startup outweighed the gain. The chunk/worker grid included 13 workers to test oversubscription. Four workers with 256 KiB chunks took 0.336 s, close to the corresponding 0.339 s serial run. This small difference does not establish a reliable advantage.

Recommend serial for small inputs and four processes with 4 MiB chunks as a starting point for the million-line workload. Retest on the target disk and CPU. The profile identifies parsing as the largest stage. Process startup, summary serialization, scheduling, file contention and merging limit scaling. Small chunks improve balance but repeat client summaries and increase transfer overhead. Large chunks reduce messages and can leave workers idle. The file fits the OS cache in these tests, so cold-disk performance may differ.

## Evidence and limits

The CSV and JSON in `evidence/` contain medians, raw wall times and configuration details. Stage times are sums of elapsed time across workers and can overlap. The IPC estimate is half the excess round-trip time for a representative payload, multiplied by chunk count. It is a rough estimate and cannot be added to stage sums to derive wall time. The probe includes pool transport and scheduling. All benchmark runs compare reports with the serial reference. Both saved million-line reports match byte for byte. Partners should review the measurements, sign the contribution log and explain the whole pipeline during the viva.
