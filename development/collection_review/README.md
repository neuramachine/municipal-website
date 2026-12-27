# Collection Desk private review workflow

This source snapshot preserves the date and evidence navigation workflow evaluated
on 82 archived PDFs. The live Desk does not import these modules. The subsequent
stricter topic reviewer is excluded.

The local Hebrew model supplies navigation hints to the initial reader. The
second reader works independently. The date review lets a reader correct a
failed citation for its own proposed value and asks for a ruling on ambiguous
dates using the original page. The opening patch describes the difference
between the lab reader and the Desk reader. Leave the live reader unchanged.

## Offline verification

From the repository root, run the following with the original study workspace.

    python3 development/collection_review/check.py /path/to/DocSegmantation

The check compares the saved Python sources and the private reader patch byte
for byte, then runs the date safeguards and Desk regression suites in separate
processes. It does not launch model requests. The study scripts retain their
original names and layout under the workspace's runs directory. They depend on
the private replay harness, signed receipts, source indexes, local runtime and
original evidence. A clean checkout alone cannot reproduce the study. The
inference entry points in the study scripts are separate from this check.

The retrospective estimate of 10.36% lower signed-in credits applies to the
82-document comparison only. The targeted topic audit still found unsupported
assignments. This snapshot does not qualify the workflow for rollout.
