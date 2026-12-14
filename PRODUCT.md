# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- ASHA and ANM field workers are the primary users. They register or find patients, record symptoms and vitals during visits, submit assessments for review, and follow up on referrals. Their workflow takes priority when role needs compete.
- PHC staff support facility intake. PHC and CHC clinicians and specialists review assessments, manage their queues, document care, and advance referrals within their permissions.
- Patients can view their records and care journey, manage appointments, and receive updates. District teams review referral delays, facility resources, and audit history.

## Product Purpose

Raksha connects rural home visits and facility care through a shared patient record. A successful handoff gives the receiving clinician the visit context and gives the referring worker an outcome and a follow-up action.

## Positioning

A frontline worker can capture supported work during a connection drop and sync it later. Each referral moves through a recorded lifecycle, from dispatch and acknowledgment to arrival, documented outcome, and follow-up.

## Operating Context

- Field workers may use a phone with intermittent connectivity. A previously authenticated worker can save supported entries locally. The Sync Center shows whether the server accepted an entry or whether it needs attention.
- Facility teams use role-specific views for patient intake, queue work, and referral transitions. The assessment screen allows immediate HIGH/CRITICAL referrals; clinician confirmation remains required before the assessment itself is marked confirmed. Lower-risk referrals from this screen retain the existing confirmation gate.
- The prototype includes seeded demo accounts and patients for developer and jury walkthroughs. Facility resource levels, workloads, and map coordinates are demonstration data.

## Capabilities and Constraints

- The patient record connects visits, observations, assessments, consultations, and referral events. Server permissions govern who can view and update them.
- Raksha's rules assign workflow risk and explain the factors behind it. The optional Lampang worker can return a five-level Emergency Severity Index (ESI) research estimate alongside that risk. Incomplete or unsupported intake, low confidence, and worker unavailability lead to clinician review. Clinicians confirm assessments and decide on care.
- Evaluation in the intended local care setting remains open. The current product is a research and workflow prototype.

## Brand Commitments

- The app uses the name Raksha. RAKSHA expands to Responsive AI-enabled Knowledge & Smart Healthcare Assistance.
- Preserve the original dark green shield and bright green heartbeat. The current interface uses the user-requested saffron theme.
- Use plain language for what was recorded, what needs review, and who acts next.

## Evidence on Hand

- The [project README](README.md) documents the demo handoff, and [the demo seed](backend/seed.py) provides synthetic records. [Product illustrations](public/images/) depict home visits and role-specific care settings.
- The [Lampang replay](docs/LAMPANG_SELECTIVE_REVIEW.md) evaluated 8,495 visits from one hospital. Of the 4,896 visits that received an estimate, 4,672 matched the recorded ESI level, yielding 95.42% exact accuracy at 57.63% coverage. The remaining 3,599 visits went to review.
- The workspace includes [the developer and AI handbook](output/pdf/RAKSHA_Developer_and_AI_Handbook.pdf) and [a five-slide jury presentation](output/presentations/RAKSHA_Jury_Presentation.pptx) for implementation and demo reference.

## Product Principles

1. **Prioritize field capture.** Keep patient lookup, intake, and follow-up easy to complete on a phone.
2. **Show where each record stands.** A worker should be able to tell whether an entry is still on the device, accepted by the server, or awaiting action.
3. **Close the referral with an outcome.** Make the receiving team's progress and the next follow-up visible to the referring team.
4. **Keep clinician judgment explicit.** Show the reasons for workflow risk and label the model result or review status in plain language.

## Accessibility & Inclusion

The language picker offers English, Hindi, and Marathi. Translation coverage varies by screen. Preserve keyboard access and mobile form usability. Express risk, sync, and referral states in text as well as color.
