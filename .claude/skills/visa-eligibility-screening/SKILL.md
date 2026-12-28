---
name: visa-eligibility-screening
description: Glossary of U.S. work-authorization, export-control and clearance terms in job postings (U.S. Person, ITAR/EAR, Public Trust, "no sponsorship now or in the future") and what each means for an F-1 / STEM OPT candidate. Use when reading or explaining eligibility wording in a job posting.
---

# Visa eligibility screening glossary

JobFit's rule engine (`jobfit/eligibility.py`) makes the actual call. Use this
glossary to read postings correctly and to explain a result. Always quote the
posting; never give legal advice. For edge cases, point the candidate to their
school's international student office (DSO).

## Candidate assumptions
F-1 student, eligible for OPT and the 24-month STEM OPT extension, will need
H-1B (or other) sponsorship to stay long term. Not a U.S. Person. Cannot hold
a U.S. security clearance.

## Terms

| Posting says | Meaning | JobFit result |
|---|---|---|
| "U.S. Person", "ITAR", "EAR", "export-controlled technology", "deemed export" | Only U.S. citizens, permanent residents (green card), refugees and asylees qualify, unless the employer gets an export licence (rare for new grads). | BLOCKED (`us_person`) |
| "U.S. citizen required", "citizens only" | Citizenship needed. | BLOCKED (`us_person`) |
| "U.S. citizen or permanent resident", "green card holders" | Excludes F-1/OPT. | BLOCKED (`us_person`) |
| "active Secret / Top Secret / TS/SCI clearance" | Clearance needed now. Clearances require citizenship. | BLOCKED (`clearance`) |
| "ability to obtain a security clearance", "may be expected to obtain" | Security clearances require citizenship. | BLOCKED (`clearance`) |
| "Public Trust" (alone) | A background/suitability check, not a security clearance. Non-citizens can often get one, but some agencies limit it, often through a residency rule. | CAVEAT (`public_trust`) |
| "lived in the U.S. 3 of the past 5 years" | Residency rule common in federal contract work. Compared with `us_since` in the profile. | BLOCKED (`residency`) if too short |
| "U.S. citizen or permanent resident" under a nice-to-have heading | A preference, not a requirement. | CAVEAT (`citizenship_preferred`) |
| Accepted-authorization list that includes "F-1 OPT" / "STEM OPT" | Open to OPT; the green-card item in the same list is not a restriction. | none |
| "currently enrolled in a Bachelor's program" | Undergrad-only co-op or internship. | BLOCKED (`undergrad_only`) for MS students |
| "clearance a plus / preferred" | Not required. | CAVEAT |
| "no sponsorship now or in the future", "must be authorized to work without sponsorship", "will not sponsor", "this role is not eligible for sponsorship", "OPT/CPT not accepted" | Employer will not file an H-1B. OPT would end with no path to stay. | BLOCKED (`sponsorship`) |
| "cannot sponsor at this time" | OPT covers the start; future H-1B unclear. Ask the recruiter. | CAVEAT |
| "must be authorized to work in the U.S." (nothing about sponsorship) | OPT counts as authorization; ask about future H-1B. | CAVEAT |
| "we sponsor visas", "H-1B sponsorship available", "OPT/STEM OPT welcome" | Good sign, but a role-specific "not for this role" sentence wins. | none |
| "graduating between X and Y", "class of 2026" | Hard window on graduation date. | BLOCKED if outside |
| Bachelor's-only programs | Grad-degree holders excluded or at a disadvantage. | CAVEAT |
| Location outside the U.S. | OPT covers U.S. employment only; needs that country's work permit. | CAVEAT |

## Traps
- Footers: "We sponsor visas" in the boilerplate does not override a body line saying this role is not eligible, and an EAR/ITAR note can sit under the benefits list.
- Double negatives: "U.S. citizenship is not required" is not a blocker.
- EEO text: "without regard to ... citizenship status" is boilerplate, not a requirement.
- E-Verify participation is required for STEM OPT employers; "we participate in E-Verify" is a good sign, not a blocker.
