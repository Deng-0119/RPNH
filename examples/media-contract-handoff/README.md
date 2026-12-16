# Media contract handoff: retain the first error and pass on an executable result

Two separate Basic jobs used the same real model version in a non-production case. The existing editor, file history, and JSON Schema validator were retained. The application that registered the handoff did not call a model.

The first draft's handoff description was missing a closing JSON double quote, so the existing validator rejected it. The original draft and independent rejection were kept. A separately identified extracted copy added only that delimiter; the reviewer verified that removing it restored the original answer. The second shift received that copy and the actual new requirements. The model was not called again to repair the first draft, and that draft did not pass as submitted.

The extracted copy agreed with all 39 existing behaviors. The next deliverable preserved 26 behaviors across three unchanged contracts and passed all 13 new cases for the changed contract. Of six records evaluated against the new requirements, two were accepted and four returned, with no false accepts or false returns. The earlier draft would have accepted two extra records. The independent software role agreed with the decision. The local application only staged the dispositions; it did not ingest or return any records in a media system.

Ordinary file history retained the same versions and handoff inputs. RPNH added evidence that the registered task waited at and continued from the same checkpoint in generation 0, that an input receipt was bound to the first deliverable, and that the next step used that deliverable and the new input. The two execution mappings and one terminal result were traceable. The model jobs did not share a session. The independent role had two separate single-item permissions and read both official drafts; registration alone does not prove receipt or acceptance.

Basic 0.3.0 is the recorded runtime version. The complete npm artifact chain for this run was not independently verified. This case does not establish production adoption, a clean public npm install, or an overall efficiency gain.
