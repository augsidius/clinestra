# Providers and extensions

The SDK works on its own. These extension points connect it to a database, a language model, an evidence source or file storage.

| Extension | Pass as | Used for |
|---|---|---|
| Store | `Harness(store=...)` | Records and the timeline |
| Packs | `Harness(packs=[...])` | Definitions |
| Language model | `Harness(llm=...)` | Prose summaries, extraction, reasoning, drafting definitions |
| Evidence | `Harness(evidence_provider=...)` | The `fetch_evidence` tool |
| Clinical models | `Harness(clinical_services=...)` | Case work-up, decision cards, entity extraction |
| Files | `Harness(blob_store=...)` | Rendered clinical documents |

## Store

| Store | Create it with |
|---|---|
| `MemoryStore` | The default. Data is lost when the process ends |
| `SQLiteStore` | `SQLiteStore("care.db")` |
| `PostgresStore` | `pip install "clinestra[postgres]"`, then a `postgresql://` URL |
| `MySQLStore` | `pip install "clinestra[mysql]"`, then a `mysql://` URL |

`store_from_url` picks the store from the URL:

```python
from clinestra import Harness
from clinestra.storage import store_from_url

h = Harness(store=store_from_url("sqlite:///care.db"))
```

To use another database, implement the `Store` protocol. See [Storage](deployment.md#storage).

## Language model

Any object with a `complete` method works.

```python
class MyModel:
    def complete(self, system, prompt, json_schema=None):
        ...   # return text, or a dict that matches json_schema

h = Harness(llm=MyModel())
```

Without a model, each tool uses its built-in fallback. See [Agent tools](tools.md#plugging-in-a-model).

## Evidence

An evidence provider returns the sources that `fetch_evidence` shows to an agent or a clinician.

```python
class ClinicLibrary:
    def search(self, query, limit=5):
        return [{"title": "Clinic hypertension SOP", "source": "Internal", "grade": "local",
                 "summary": "Recheck within two weeks.", "url": "https://example.org/sop-12"}]

h = Harness(evidence_provider=ClinicLibrary())
```

If there is no provider, or it fails, `fetch_evidence` searches the evidence in your packs. clinestra-platform ships five [starter evidence packs](https://github.com/augsidius/clinestra-platform/blob/main/docs/evidence.md).

## Clinical models

`clinical_services` adds the `case_workup`, `decision_cards`, `extract_entities` and `clinical_model` tools. clinestra-agents includes an adapter for the [Augsidius Graphite API](https://github.com/augsidius/clinestra-agents/blob/main/docs/clinical_models.md).

A service that can't answer raises `clinestra.providers.ClinicalServiceError`, and the tool carries on without it.

## Files

`MemoryBlobStore` is the default and `LocalBlobStore("folder")` writes to disk. For S3 or another service, implement two methods:

```python
class MyBlobs:
    def put(self, key, data, content_type):
        ...   # store the bytes and return a reference

    def get(self, ref):
        ...   # return the bytes
```
