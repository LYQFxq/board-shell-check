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
钣金协同工作台 · 板壳校核, 0.3.2 local UI correction/revalidation version. Reuse only the self-owned brand asset. Do not include former bending/tooling, SolidWorks/AutoCAD bridges or company projects.

## Evidence on Hand
The final 0.3.2 non-UI stage passed 169 Python tests, 24 Node adapter tests, eleven fresh source-native cases and eleven fresh final frozen-CLI cases, plus strict report recomputation and HTML/SVG checks. Runtime byte equality was observed for 988 actual EXE/internal dependency files during and after the frozen run. V-notch: four holes pass, four bounding-box overruns zero, actual outline false and overall fail. These do not certify visible GUI behavior.

The user deferred GUI and recording on 2026-12-12. Two GUI attempts ended without acceptance under minimized/unmapped window state; failed footage remains local history. No new accepted movie exists. Fresh 104/38-second local narration and a pending real-footage edit plan are ready. Three clearly pending local stage archives are prepared after the final clean commit; full four-archive acceptance remains gated. No upload or remote is authorized.

## Product Principles
Acceptance belongs to exact source and executable SHA256 values. Real-native source execution, frozen execution, native GUI events, actual image inspection and final movie technical checks are independent evidence. Normal EDA-managed system data/cache is authorized; project artifacts and configurable working files stay on D. This exception does not authorize arbitrary C-drive changes or certify an unfinished validation layer. Current movies must use the current-build capture, with original-speed intervals and honest automated-operation labeling.

Explicit datum and direction; provenance visible; native reread on checks; selected/excluded hole scope visible; unknown dimensions and original-CAD error stay unknown; stale results cannot be exported; reports retain recomputable geometry and summaries without raw triangles or private absolute paths. Digital, electrical and physical validation are separate. Local-only preparation; no registration, upload, publication or remote repository. Public licensing is not finalized; official battery/555-breathing/Type-C practice remains incomplete.
