# Attribution — vendored Kubernetes documentation

52 of the 54 documentation files in this directory are **not original work** and are **not covered
by this repository's MIT license**.

The two exceptions are `incident-response-runbook.html` and `oncall-escalation-policy.html`,
which are synthetic operational documents written for this repository. They contain no
upstream Kubernetes content and are covered by the repository's MIT licence like the rest
of the code. See `seed/docs/README.md` for the injection test fixture the runbook carries.

## Source and licence

| | |
|---|---|
| **Source** | The Kubernetes documentation — <https://kubernetes.io/docs/> |
| **Copyright** | The Kubernetes Authors |
| **Licence** | [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/) |
| **Upstream repository** | <https://github.com/kubernetes/website> |

CC BY 4.0 permits redistribution and adaptation, including commercially, provided
attribution is given and changes are indicated. This file is that attribution.

## Changes made to the originals

These are **modified copies**, not faithful reproductions:

1. **Extracted from rendered HTML pages**, so each file still carries page furniture
   from kubernetes.io — the page title line, "Last modified …", "suggest an
   improvement", and third-party-content disclaimers. Prose was not rewritten.
2. **Re-encoded into mixed formats** (`.pdf`, `.docx`, `.html`, `.txt`) to exercise
   the multi-format ingestion path. The format distribution is arbitrary and carries
   no meaning.
3. **Renamed** to a flattened `section__subsection__page` scheme reflecting the
   original URL path.
4. **Five pages added 2026-08-21** — `tasks__debug__debug-application__debug-pods`,
   `concepts__workloads__pods__pod-lifecycle`, `concepts__containers__images`,
   `concepts__configuration__manage-resources-containers`, and
   `tasks__run-application__horizontal-pod-autoscale`. These were fetched from the live
   kubernetes.io site rather than from the same snapshot as the original 47, so their
   content is newer. They are text extractions of the rendered page, so they carry less
   page furniture than the originals.

Content accuracy is not maintained against upstream. Treat these as a frozen
retrieval fixture, not as a reference for operating Kubernetes — always read the
current docs at kubernetes.io.

## Note for secret scanners

`concepts__configuration__secret.txt` is the upstream page about Kubernetes Secrets
and therefore contains **example** base64 blobs, including a `.dockerconfigjson`
sample that decodes to a dummy `opensesame` credential and a sample password.

These are verbatim upstream documentation examples. They are not credentials, have
never been valid anywhere, and are safe to ignore if a scanner flags them.
