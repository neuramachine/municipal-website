# Reader presentation rules

Preserve the approved Reader outside the requested change. This applies to all views, including changes caused by new data, text, shared code, account state and loading or error states. Only Igor can approve specific changes to the design references, these rules, checks or tolerances.

## Shared design

| Area | What to preserve |
| --- | --- |
| Typography | Use the existing Assistant faces and weights, Hebrew reading order and logical CSS properties. Keep dates, numbers and identifiers in their original order with the shared text renderer. Keep brief answer text at least 16 CSS pixels with at least 20 pixels between baselines. |
| Color and shape | Use the tokens in `unified.css` for text, headings, actions, surfaces, borders and radii. Blue and amber notes keep their distinct headings, icons and meanings. Reuse the existing focus, hover, selected, disabled and reduced-motion behavior. |
| Layout | Use the shared frame, map columns and breakpoints. Keep search, tabs and navigation aligned. Buttons, labels, icons and focus indicators must stay clear of one another. Long labels may wrap. Preserve touch targets and keyboard access. |
| Shared components | Reuse the existing toolbar, tiles, brief, timeline, dialogs and source viewer. Scope fixes to the owning component. Do not add per-record, municipality or Hebrew wording exceptions, global overrides or a second layout for the same task. |

## Reading and navigation

- **Map and brief** — Keep the map and the reading panel side by side on desktop with their bottom edges aligned. The map keeps its selection and camera when returning to the list. On phones the map and results share the existing vertical flow. A standalone brief keeps its own reading area.
- **Short answers** — Keep the title, location and date, answer, supporting notes and actions in order. Keep the label above its paragraph when it fits. Use spare height for separation and padding across the reading area. Reclaim side padding before combining labels and text. Keep the source and wider-view actions clear. At the tested desktop map sizes leave at least 12 CSS pixels between the lead and first note and between the two notes.
- **Variable content** — Preserve every fact, qualification and source that is present. Omitted notes need no empty placeholders. Let long answers scroll inside the reading area when necessary. Verify the last line and controls are reachable. Never force a fit by hiding overflow, clamping an answer, removing information or shrinking type below the reading size.
- **Wider view and sources** — Preserve the timeline, reading panels and source footer. Changing a date must keep the visible timeline and panels stable. Keep stage evidence distinct from general sources. Test opening a citation and returning to the same selection. Preserve focus and browser history.

## Before and after every rendering change

1. Confirm the checkout, loaded source and edition in Dev on port 31982. Verify the current unified preview on port 31990. Keep the same browser versions, data, account state and viewport for both captures. For an intended data change identify the two editions. Respect the separate content worktree and preview restrictions in [AGENTS.md](../../AGENTS.md).
2. From the website root, capture the current screens **before editing**. Use a fresh directory outside the checkout.

```sh
development/municipal_website/deployment/macos/local-rag.command --check
export NODE_PATH="$(npm root -g)"
cd development/municipal_unified
review=$(mktemp -d)
node check-presentation.cjs --capture "$review/before"
```

3. Confirm the edited source has loaded. Run each command and retain failures. Also test the actual reported state and viewport, including signed-in or unusual content when relevant.

```sh
../municipal_website/deployment/macos/local-rag.command --check
node check.cjs
node check-brief.cjs
node check-presentation.cjs --capture "$review/after"
node check-presentation.cjs --compare "$review/before"
node check-presentation.cjs
```

- `check.cjs` checks served files, navigation and interactions. It also runs the presentation checks. `check-brief.cjs` exercises real GovMap gestures and checks the loaded catalog for overlaps, clipping, unused space and access to the footer.
- `check-presentation.cjs` uses a guest profile and the local map for reproducible screens. It covers home, a brief opened from the map, a direct brief, a source, a timeline, discovery and investigation. It runs Chromium at 1196 × 672 and 1376 × 832, and WebKit at 390 × 844 and 320 × 640. These samples supplement the affected flow.
- A comparison fails on any changed pixel, changed size, missing image or unexpected image. Review the before, after and highlighted differences it reports. Fix unintended changes and show Igor the affected desktop and phone pairs. Report functional checks, layout, visual differences and approval separately.
- The default comparison reads only `ui-approved/`. Until Igor approves the initial images, the standalone command reports pending review and exits unsuccessfully. The main suite still checks layout and reports pending visual approval. A matching local comparison cannot confer approval. Keep candidate images outside the reference folder. Never promote, rewrite or remove references without Igor's explicit approval of the exact change.
