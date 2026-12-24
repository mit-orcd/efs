# D9 — Call tracing formats for K307

Discovery for alpha 1.3, 2026-12-23. Documentation review from local devel
`c4e7e6a5b6e1a28b50c04f054a2439b17b907b28`.

## Ingest and display

Tempo's distributor accepts OTLP over gRPC or HTTP, Jaeger over Thrift or
gRPC, Zipkin, and Kafka through configured receivers. Tempo recommends OTLP
over gRPC. OTLP/HTTP also defines binary Protobuf and JSON Protobuf payloads
for `POST /v1/traces`. Those carry an `ExportTraceServiceRequest` with
resource and instrumentation-scope groups containing spans.
[Tempo distributor](https://grafana.com/docs/tempo/latest/reference-tempo-architecture/components/distributor/),
[OTLP protocol](https://opentelemetry.io/docs/specs/otlp/).

Grafana Explore queries Tempo by trace ID or TraceQL and renders the trace
waterfall. Explore's Tempo data source also supports local OTLP JSON import
for visualization without a running Tempo backend. The Jaeger and Zipkin
data sources have separate file imports for Jaeger trace JSON and Zipkin v2
span JSON. K307 can target OTLP for live export and use OTLP JSON for
offline inspection.
[Tempo query editor](https://grafana.com/docs/grafana/latest/datasources/tempo/query-editor/),
[Grafana OTLP file workflow](https://grafana.com/docs/grafana/latest/setup-grafana/configure-grafana/configure-tracing/),
[Jaeger import](https://grafana.com/docs/grafana/latest/datasources/jaeger/query-editor/),
[Zipkin import](https://grafana.com/docs/grafana/latest/datasources/zipkin/query-editor/).

## Proposed EFS record and OTLP mapping

| Capture in EFS | OTLP mapping |
| --- | --- |
| Logical trace ID and unique call ID within that trace | Nonzero 16-byte `trace_id` and nonzero 8-byte `span_id`. OTLP JSON uses hex strings. |
| Direct parent call ID, when present | `parent_span_id`, empty at the root. Propagate trace context at RPC boundaries so the receiver can create its own span in the same trace. Use links for additional causal predecessors. |
| Operation and call role | Stable operation `name` plus span `kind`, such as CLIENT, SERVER or INTERNAL. |
| Start in Unix epoch nanoseconds and elapsed time in nanoseconds | `start_time_unix_nano` and `end_time_unix_nano`, with end computed as start plus elapsed. OTLP JSON encodes these 64-bit values as decimal strings. |
| Host and EFS service identity | Resource attributes `host.name`, `host.id` when available, and `service.name`. |
| Outcome and related diagnostics | Span `status` (UNSET by default, ERROR on failure, OK for explicit success). Preserve an EFS result or errno as a span attribute when applicable. Carry the same trace and span IDs in related logs. Grafana's trace-to-logs navigation requires a configured correlation. |

[OTLP span schema](https://github.com/open-telemetry/opentelemetry-proto/blob/main/opentelemetry/proto/trace/v1/trace.proto),
[OpenTelemetry trace model](https://opentelemetry.io/docs/specs/otel/trace/data-model/),
[Host conventions](https://opentelemetry.io/docs/specs/semconv/resource/host/),
[Service conventions](https://opentelemetry.io/docs/specs/semconv/resource/service/),
[Log correlation fields](https://opentelemetry.io/docs/specs/otel/compatibility/logging_trace_context/),
[Grafana Tempo data source](https://grafana.com/docs/grafana/latest/datasources/tempo/).

## Cross-host clock alignment

OTLP carries epoch timestamps and causal IDs. A clock offset can put a
server span before its caller on the waterfall even when the parent IDs
are correct. The reviewed Tempo and Grafana documentation offers no
cross-host synchronization or timestamp correction guarantee. Jaeger's
query service documents a configurable heuristic that shifts spans based
on causal relationships. For example, it can center a server span within
its client span by assuming symmetric request and response delay. That
adjustment belongs to the Jaeger query path and yields an inferred
placement. It supplies no evidence that Tempo applies the same adjustment
to spans sent through its Jaeger receiver.
[OTLP span schema](https://github.com/open-telemetry/opentelemetry-proto/blob/main/opentelemetry/proto/trace/v1/trace.proto),
[Jaeger skew adjustment](https://www.jaegertracing.io/docs/2.23/deployment/configuration/#clock-skew-adjustment).

For K307, take an epoch timestamp at the call's start and measure local
elapsed time on a monotonic clock to avoid the effect of wall-clock steps
during the call. Synchronize participating hosts to a common time reference
and record each host's synchronization state and estimated clock error
near capture. With chrony, tracking reports the inputs to an estimated
absolute bound (absolute system-time offset plus root dispersion plus half
the root delay, assuming the reference is correct). Withhold cross-host
ordering or one-way latency claims when the observed separation is within
the combined clock uncertainty. Keep the original timestamps if applying
a later adjustment. Host offsets, achievable precision, and behavior in
the target Tempo and Grafana versions remain unverified. No host checks,
trace export or viewer session ran for this discovery.
[chronyc tracking](https://chrony-project.org/doc/4.5/chronyc.html).
