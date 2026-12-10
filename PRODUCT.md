# Product
<!-- impeccable:product-schema 1 -->

## Platform
Windows native desktop, Python Tkinter; local operation and local artifacts.

## Stack
Python 3.12 standard library, official JLC EDA native CLI/API, ASCII millimetre DXF, explicit source JSON for assembly dimensions. No app runtime language-model dependency.

## Users
Mechanical and electronics collaborators checking an original populated PCB against its mounting base, lid space and a side-wall service opening. Reviewers must be able to reproduce the geometry and every declared source assumption.

## Product Purpose
Read the selected native PCB and its component origins/rotations, explicitly select and pair installation circles, and inspect mounting deviation, outline coverage, component installation heights and a limited U-Z interface envelope. Missing metadata produces an incomplete result rather than zero or a complete pass.

## Capabilities and Constraints
One closed straight outline; supported circular hole candidates including locally verified footprint geometry; explicit circular selection and one-to-one pairs; XY translation and quarter turns; per-REF sourced height profiles; rectangular side-wall openings in a defined U-Z frame. No all-hole fitting. Preserve source projects by reading complete copies. Reject unsupported holes, independent cutouts, bottom-side mirrors or incomplete footprint-source coverage. Interface projections do not validate cable/tool paths, connector mating or full 3D interference.

## Brand Commitments
钣金协同工作台 · 板壳校核, v0.2 local acceptance development version. Reuse only the self-owned brand asset. Do not include the former bending, tooling, SolidWorks/AutoCAD bridges or company projects.

## Evidence on Hand
Original 80 x 60 populated-board design with 13 public-library components, mechanical dimension definitions, assembly-normal/low-lid/bad-opening/missing-height/rotated90/tall-cap inputs and dimensioned digital model. Native generation/readback, new UI, reports and rebuilt-package acceptance are being verified this round. Do not inherit v0.1 passes or present authored input files as tested output.

## Product Principles
Explicit datum and direction; source provenance visible; actual native reread on checks; selected versus excluded hole scope visible; unknown dimensions stay unknown; stale results cannot be exported; reports preserve recomputable inputs without private absolute paths. Digital, electrical and physical validation are separate. Local-only preparation; no registration, upload, publication or remote repository.
