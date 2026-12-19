# Nextflow weblog fixtures

Real event streams captured from Nextflow 26.10.8 with the `nf-weblog` plugin,
one JSON event per line, in the order Nextflow sent them. Local paths and user
names were replaced with neutral placeholders; nothing else was changed.

| File | Run |
| --- | --- |
| `success.jsonl` | `nextflow run main.nf`: task `FASTQC (s2)` fails on its first attempt and is retried, the run succeeds |
| `resumed.jsonl` | `nextflow run main.nf -resume` of that run: every task is cached (`includeCached = true`) |
| `failed.jsonl` | the same pipeline with `FASTQC (s2)` always failing and `errorStrategy 'terminate'` |

`main.nf` and `nextflow.config` are the pipeline and configuration that
produced them; to capture new streams, point `weblog.url` at a request logger.
