# Deployment instructions

When the user requests only `GIT`, commit and push the requested changes. Skip data capture and deployment.

For a Katzrin deployment to `municipalityguide.org`, follow the [Mac release guide](macos/RELEASE.md). Check the reviewed local data as well as the Git diff. Reuse the approved snapshot for a verified code-only release. Refresh changed data and verify its sources before publishing. Run the full readiness checks on either path and keep the current release serving if a required check fails.
