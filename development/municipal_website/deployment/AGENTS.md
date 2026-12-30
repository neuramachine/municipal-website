# Deployment instructions

For each Reader release, verify that the clean checkout includes [the mobile Chrome check](../../municipal_unified/check-mobile-chrome.cjs) in the full suite. Require `PASS mobile Chrome GovMap` and cold and repeat timings in the verified Reader log before switching. Follow [Cold mobile Chrome](macos/RELEASE.md#cold-mobile-chrome) for the public checks and failure procedure.

When the user requests only `GIT`, commit and push the requested changes. Skip data capture and deployment.

For a Katzrin deployment to `municipalityguide.org`, follow the [Mac release guide](macos/RELEASE.md). Check the reviewed local data as well as the Git diff. Reuse the approved snapshot for a verified code-only release. Refresh changed data and verify its sources before publishing. Run the full readiness checks on either path and keep the current release serving if a required check fails.

For every municipality deployment, use the [qualification runner](verification/AUTOMATIC_REVIEW.md) from the clean release checkout. It runs the full Reader and GovMap regression suite. Require the candidate's passing `reader_regression` result and matching `reader-regression.log` alongside all existing QA evidence. Stop before promotion on a failure, missing evidence or a preview mismatch. Report the failed stage and retain its log. Never update approved images or relax a test to clear a release.
