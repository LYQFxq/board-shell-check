# Product
<!-- impeccable:product-schema 1 -->

## Platform
Windows native desktop, Python Tkinter; local operation and local artifacts.

## Stack
Python 3.12 standard library, official JLC EDA native CLI/API, ASCII millimetre DXF or explicitly configured ASCII/binary STL sections, explicit source JSON for assembly dimensions. No app runtime language-model dependency.

## Users
Mechanical and electronics collaborators checking an original populated PCB against its mounting base, lid space and a side-wall service opening. Reviewers must be able to reproduce the geometry and every declared source assumption.

## Product Purpose
Read the selected native PCB and its component origins/rotations, explicitly select and pair installation circles, and inspect mounting deviation, outline coverage, component installation heights and a limited U-Z interface envelope. Mechanical input may be DXF or an explicitly selected STL section. Missing dimensions or insufficient mesh precision produce an incomplete result rather than zero or a complete pass.

## Capabilities and Constraints
One closed straight PCB outline; locally verified circular hole candidates, explicit selection and one-to-one pairs; XY translation and quarter turns; per-REF sourced heights; rectangular side-wall openings in a declared U-Z frame. STL sections require exactly one connected closed surface shell; multi-shell or unknown-shell input is rejected before any section-hole candidate is generated. Use separately exported single-shell parts or millimetre DXF; arbitrary assemblies are unsupported. The raw reading API retains multi-shell data for diagnosis, while the current atomic UI read/slice flow may only show an error; a visible multi-shell preview is not claimed. STL error intervals refer only to the chosen mesh section. Coarse, unresolved or tolerance-straddling cases stay incomplete. No all-hole fitting, unit guessing or automatic installation-plane inference. No original CAD accuracy, manufacturing, through-hole, full self-intersection, solid-validity or general 3D-interference guarantee.

## Brand Commitments
钣金协同工作台 · 板壳校核, 0.3.1 local correction/revalidation version; v0.3 remains the feature-family label in candidate subtitles. Reuse only the self-owned brand asset. Do not include former bending/tooling, SolidWorks/AutoCAD bridges or company projects.

## Evidence on Hand
v0.2 DXF source/frozen CLI eight-case evidence remains separate history. 0.3.0 completed ten single-shell native source/frozen cases and report checks but omitted the multi-shell internal-solid-pillar counterexample; its records are historical and cannot certify 0.3.1. The 0.3.1 shell guard is implemented and 18 STL parser tests pass; the new ten-case fresh native run and five read-only refusals completed with unchanged inputs, and all ten current JSON/HTML reports passed offline whole-result/table/SVG validation. The current frozen CLI (SHA256 755820b2...) independently completed the same ten cases in an isolated directory, with source-numeric equality, whole-result recomputation, unchanged original/copied inputs and runtime. The final frozen GUI (60dbd3a4...) completed seven live-native automated GUI integration cases and exports, with 21 native stages and equality to the matching native baselines; actual window frames were inspected. This is not a human manual-clicking claim. Review/promo narrated and silent films were generated, fully decoded and checked; all 26 extracted final-film frames were individually inspected by a Codex model. No new browser-render claim is made. Original board has 13 public-library components, 33 pins and 8 nets; copper unrouted and schematic DRC warnings remain. Existing 100.4/35-second local narration has technical checks, no spoken patch-version or multi-shell promise, and can be matched only to new 0.3.1 footage. Old raw footage is excluded. Technical media and selected-frame visual checks passed; subjective listening or whole-film human viewing is not claimed. Tall-cap is research only.

## Product Principles
The latest DPI display correction retains the local preview version number 0.3.1, so acceptance belongs to exact source and executable SHA256 values, not the shared version label. The final build has live-native automated GUI integration and actual window image inspection records; acceptance remains tied to those exact bytes. The user subsequently authorized normal EDA system user-data/cache while keeping the project and generated artifacts on D, allowing native diagnosis and validation to resume. That exception does not grant arbitrary C-drive changes or pre-certify six EDA GUI cases and final review/promotional movies. Old footage must not stand in for a new-build demonstration.

Explicit datum and direction; provenance visible; native reread on checks; selected/excluded hole scope visible; unknown dimensions and original-CAD error stay unknown; stale results cannot be exported; reports retain recomputable geometry and summaries without raw triangles or private absolute paths. Digital, electrical and physical validation are separate. Local-only preparation; no registration, upload, publication or remote repository. Public licensing is not finalized; official battery/555-breathing/Type-C practice remains incomplete.
