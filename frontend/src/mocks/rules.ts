import type { RuleOut, RuleVersionOut } from '../api/types';

/**
 * Mirrors rules/*.yaml in the repo (CMS CY2027 marketing provisions effective
 * 2026-10-01) plus one labeled-synthetic agency internal policy so the
 * under-restrictive direction is exercised. Contracts / dependents are filled
 * in by the mock server from the edge and contract tables.
 */

const SEEDED = '2026-09-21T14:02:11Z';

function v(
  code: string,
  partial: Omit<RuleVersionOut, 'id' | 'created_at' | 'git_commit'> & { git_commit?: string },
): RuleVersionOut {
  return {
    id: `rv-${code}-${partial.version}`,
    created_at: SEEDED,
    git_commit: partial.git_commit ?? 'seed',
    ...partial,
  };
}

export const RULES: RuleOut[] = [
  {
    id: 'rule-soa-48h-wait',
    code: 'soa-48h-wait',
    title: 'Scope of Appointment — 48-hour waiting period before a personal marketing appointment',
    regulator: 'CMS',
    citation: '42 CFR 422.2264(c)(3) (paragraph-level citation — verify)',
    applies_to: ['MA', 'PDP'],
    summary:
      'The CY2024 rule required a Scope of Appointment to be documented at least 48 hours before a personal marketing appointment (with limited exceptions). The CY2027 rule eliminated the waiting period effective 2026-10-01. The SOA itself is still required.',
    source_url: '',
    versions: [
      v('soa-48h-wait', {
        version: 1,
        status: 'in_force',
        effective_from: '2023-09-30',
        effective_to: '2026-09-30',
        change_classification: 'INITIAL',
        clause_text:
          '[CY2024, paraphrased] A personal marketing appointment may not occur sooner than 48 hours after the Scope of Appointment is documented, except for walk-ins and when the beneficiary is within the last four days of an election period.',
        summary: 'SOA must precede the appointment by at least 48 hours.',
        params: {
          min_hours_between_soa_and_appointment: 48,
          exceptions: ['walk_in', 'last_four_days_of_election_period'],
        },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.federalregister.gov/documents/2023/04/12/2023-07115/',
      }),
      v('soa-48h-wait', {
        version: 2,
        status: 'eliminated',
        effective_from: '2026-10-01',
        effective_to: null,
        change_classification: 'REMOVES_REQUIREMENT',
        clause_text:
          '[Paraphrase of 42 CFR 422.2264(c)(3) as amended by the CY2027 final rule, 91 FR 17384 (Apr. 6, 2026), regulatory text at 91 FR 17583 (paragraph-level citation — verify)] The 48-hour waiting period between SOA completion and a personal marketing appointment is eliminated. The SOA requirement itself remains.',
        summary: 'Waiting period removed; SOA still required.',
        params: { min_hours_between_soa_and_appointment: 0, soa_still_required: true },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.federalregister.gov/documents/2026/04/06/2026-06600/',
      }),
    ],
    in_force_version: 1,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-tpmo-disclaimer-timing',
    code: 'tpmo-disclaimer-timing',
    title: 'TPMO disclaimer — when it must be delivered on a sales call',
    regulator: 'CMS',
    citation: '42 CFR 422.2267(e)(41) (and 423.2267(e)(41) for Part D)',
    applies_to: ['MA', 'PDP'],
    summary:
      'Third-party marketing organizations must convey the TPMO disclaimer verbally on sales calls. The CY2024 rule tied delivery to a clock (within the first minute); the CY2027 rule replaced the clock with an ordering requirement (prior to the discussion of any benefits).',
    source_url: 'https://www.law.cornell.edu/cfr/text/42/422.2267',
    versions: [
      v('tpmo-disclaimer-timing', {
        version: 1,
        status: 'in_force',
        effective_from: '2023-09-30',
        effective_to: '2026-09-30',
        change_classification: 'INITIAL',
        clause_text:
          '[CY2024 text, paraphrased from 88 FR 22120] The TPMO disclaimer must be conveyed verbally within the first minute of a sales call.',
        summary: 'Timer basis — first 60 seconds of the call.',
        params: { basis: 'timer', window_seconds: 60 },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.federalregister.gov/documents/2023/04/12/2023-07115/',
      }),
      v('tpmo-disclaimer-timing', {
        version: 2,
        status: 'in_force',
        effective_from: '2026-10-01',
        effective_to: null,
        change_classification: 'MODIFIES',
        clause_text:
          '[42 CFR 422.2267(e)(41), as amended 91 FR 17583] The disclaimer must be "verbally conveyed ... prior to the discussion of any benefits" on sales calls; electronically when using email, online chat, or other electronic means; prominently displayed on TPMO websites; and included in print and television advertisements.',
        summary: 'Ordering basis — before any discussion of benefits; the 60-second timer is gone.',
        params: { basis: 'ordering', before: 'benefits_discussion' },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.law.cornell.edu/cfr/text/42/422.2267',
      }),
    ],
    in_force_version: 1,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-call-recording-retention',
    code: 'call-recording-retention',
    title: 'Marketing and sales call recording — retention period and scope',
    regulator: 'CMS',
    citation: '42 CFR 422.2274(g)(2)(ii)',
    applies_to: ['MA', 'PDP'],
    summary:
      'TPMOs must record marketing and sales calls in their entirety. Before CY2027 the recording paragraph stated no retention period; CMS applied the general 10-year record-retention rule (42 CFR 422.504(d)). The CY2027 rule writes a 6-year period into 422.2274(g)(2)(ii) (years 4–6 may be audio or a complete transcript) and drops "enrollment" from the list of calls in that paragraph; the preamble calls enrollment-call retention out of scope. Where enrollment calls now sit is carried as disputed; verify with counsel.',
    source_url: 'https://www.law.cornell.edu/cfr/text/42/422.2274',
    versions: [
      v('call-recording-retention', {
        version: 1,
        status: 'in_force',
        effective_from: '2022-10-01',
        effective_to: '2026-09-30',
        change_classification: 'INITIAL',
        clause_text:
          '[42 CFR 422.2274(g)(2)(ii), text from 2023-09-30; eCFR 2026-01-01] "Record all marketing, sales, and enrollment calls, including the audio portion of calls via web-based technology, in their entirety." (The 2022 text read "Records all calls with beneficiaries in their entirety, including the enrollment process.") No period is stated here; CMS advised recordings follow the 10-year retention of 42 CFR 422.504(d) (91 FR 17384 preamble).',
        summary: 'Record all marketing, sales and enrollment calls; 10-year retention via 422.504(d).',
        params: {
          retention_years: 10,
          retention_source: '42 CFR 422.504(d)',
          scope: 'all_marketing_sales_and_enrollment_calls',
        },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.ecfr.gov/current/title-42/section-422.2274',
      }),
      v('call-recording-retention', {
        version: 2,
        status: 'in_force',
        effective_from: '2026-10-01',
        effective_to: null,
        change_classification: 'LOOSENS',
        clause_text:
          '[42 CFR 422.2274(g)(2)(ii), as amended by the CY2027 rule (91 FR 17384; regulatory text at 91 FR 17583), per LII and eCFR] "All marketing and sales calls, including the audio portion of calls conducted via web-based technology, must be recorded and retained in their entirety for a minimum period of 6 years." Years 1–3 audio; years 4–6 audio or a complete transcript. Per the preamble the 6-year limit also covers recordings already stored: marketing/sales calls older than 6 years may be discarded.',
        summary: 'Retention 6 years, written into the paragraph; enrollment calls dropped from it (disputed).',
        params: {
          retention_years: 6,
          audio_years: 3,
          transcript_allowed_after_years: 3,
          scope: 'all_marketing_and_sales_calls',
        },
        disputed: true,
        dispute_note:
          'The CY2027 text drops "enrollment" from the calls listed in (g)(2)(ii), and the preamble calls enrollment-call retention "out of scope". It is not settled whether enrollment calls now fall back to the 10-year retention of 42 CFR 422.504(d). (Correction 2026-09-23: an earlier version of this note cited a trade source as saying the rule narrowed recording to enrollment calls; the source, re-read, says the opposite.) Backstop carries the 6-year CFR reading for marketing and sales calls and flags this version for counsel review; nothing downstream silently picks a side.',
        source_url: 'https://www.law.cornell.edu/cfr/text/42/422.2274',
      }),
    ],
    in_force_version: 1,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-superlatives',
    code: 'superlatives',
    title: 'Superlatives in marketing materials and sales language',
    regulator: 'CMS',
    citation: '42 CFR 422.2262 (marketing standards; paragraph-level citation — verify)',
    applies_to: ['MA', 'PDP'],
    summary:
      'The CY2024 rule prohibited superlatives ("best", "most") unless substantiated by current or prior-year data. The CY2027 rule removed the prohibition on superlatives without supporting documentation; the general ban on misleading or materially inaccurate statements remains. Medigap advertising is state-regulated (NAIC Model 660) and is out of scope for this rule.',
    source_url: '',
    versions: [
      v('superlatives', {
        version: 1,
        status: 'in_force',
        effective_from: '2023-09-30',
        effective_to: '2026-09-30',
        change_classification: 'INITIAL',
        clause_text:
          '[CY2024, paraphrased] Marketing may not use superlatives unless the superlative is substantiated with supporting data from the current or prior contract year.',
        summary: 'Superlatives prohibited unless substantiated by data.',
        params: { superlatives: 'prohibited_unless_substantiated', substantiation_required: true },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.federalregister.gov/documents/2023/04/12/2023-07115/',
      }),
      v('superlatives', {
        version: 2,
        status: 'in_force',
        effective_from: '2026-10-01',
        effective_to: null,
        change_classification: 'LOOSENS',
        clause_text:
          '[Paraphrase of 42 CFR 422.2262 intro and (a)(1)(i) as amended by the CY2027 final rule, 91 FR 17384 (Apr. 6, 2026), regulatory text at 91 FR 17583] The prohibition on superlatives in marketing materials without supporting documentation is removed. Materially inaccurate or misleading statements remain prohibited.',
        summary: 'Documentation requirement removed; misleading statements still banned.',
        params: {
          superlatives: 'permitted',
          substantiation_required: false,
          misleading_still_prohibited: true,
        },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.federalregister.gov/documents/2026/04/06/2026-06600/',
      }),
    ],
    in_force_version: 1,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-tpmo-disclaimer-text',
    code: 'tpmo-disclaimer-text',
    title: 'TPMO disclaimer — required wording',
    regulator: 'CMS',
    citation: '42 CFR 422.2267(e)(41)(i)-(ii)',
    applies_to: ['MA', 'PDP'],
    summary:
      'The exact disclaimer text a TPMO that does not represent every plan must use. The CY2024 wording referred beneficiaries to Medicare.gov, 1-800-MEDICARE, or the State Health Insurance Assistance Program (SHIP); the CY2027 wording (per LII, checked 2026-09-21) drops the SHIP reference. Websites, emails, chat, print and TV must carry it; sales calls must convey it verbally.',
    source_url: 'https://www.law.cornell.edu/cfr/text/42/422.2267',
    versions: [
      v('tpmo-disclaimer-text', {
        version: 1,
        status: 'in_force',
        effective_from: '2023-09-30',
        effective_to: '2026-09-30',
        change_classification: 'INITIAL',
        clause_text:
          '"We do not offer every plan available in your area. Currently we represent [insert number of organizations] organizations which offer [insert number of plans] products in your area. Please contact Medicare.gov, 1-800-MEDICARE, or your local State Health Insurance Program (SHIP) to get information on all of your options."',
        summary: 'CY2024 wording — includes the SHIP referral.',
        params: {
          required_phrases: [
            'We do not offer every plan available in your area',
            'Please contact Medicare.gov, 1-800-MEDICARE, or your local State Health Insurance Program',
          ],
          mentions_ship: true,
        },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.federalregister.gov/documents/2023/04/12/2023-07115/',
      }),
      v('tpmo-disclaimer-text', {
        version: 2,
        status: 'in_force',
        effective_from: '2026-10-01',
        effective_to: null,
        change_classification: 'CLARIFIES',
        clause_text:
          '[42 CFR 422.2267(e)(41)(i), per LII 2026-09-21] "We do not offer every plan available in your area. Currently we represent [insert number of organizations] organizations which offer [insert number of plans] products in your area. Please contact Medicare.gov or 1-800-MEDICARE to get information on all of your options."',
        summary: 'CY2027 wording — SHIP referral removed.',
        params: {
          required_phrases: [
            'We do not offer every plan available in your area',
            'Please contact Medicare.gov or 1-800-MEDICARE',
          ],
          mentions_ship: false,
        },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.law.cornell.edu/cfr/text/42/422.2267',
      }),
    ],
    in_force_version: 1,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-soa-educational-events',
    code: 'soa-educational-events',
    title: 'Scope of Appointment collection at educational events',
    regulator: 'CMS',
    citation: '42 CFR 422.2264(c)(2) (paragraph-level citation — verify)',
    applies_to: ['MA', 'PDP'],
    summary:
      'The CY2024 rule barred collecting Scope of Appointment forms at educational events and imposed a 12-hour gap before a marketing event at the same location. The CY2027 rule permits SOA collection at educational events and removes the 12-hour gap.',
    source_url: '',
    versions: [
      v('soa-educational-events', {
        version: 1,
        status: 'in_force',
        effective_from: '2023-09-30',
        effective_to: '2026-09-30',
        change_classification: 'INITIAL',
        clause_text:
          '[CY2024, paraphrased] Scope of Appointment forms and Business Reply Cards may not be collected at educational events; a marketing event may not begin within 12 hours of an educational event at the same location.',
        summary: 'No SOA collection at educational events; 12-hour gap.',
        params: {
          soa_collection_at_educational_events: 'prohibited',
          educational_to_marketing_gap_hours: 12,
        },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.federalregister.gov/documents/2023/04/12/2023-07115/',
      }),
      v('soa-educational-events', {
        version: 2,
        status: 'in_force',
        effective_from: '2026-10-01',
        effective_to: null,
        change_classification: 'REMOVES_REQUIREMENT',
        clause_text:
          '[42 CFR 422.2264(c)(1)(ii)(D) and (c)(2)(i) as amended by the CY2027 rule, 91 FR 17384; per eCFR] SOA collection at educational events is permitted; the 12-hour educational-to-marketing gap is eliminated.',
        summary: 'SOA collection at educational events allowed; gap removed.',
        params: {
          soa_collection_at_educational_events: 'permitted',
          educational_to_marketing_gap_hours: 0,
        },
        disputed: false,
        dispute_note: '',
        source_url: 'https://www.federalregister.gov/documents/2026/04/06/2026-06600/',
      }),
    ],
    in_force_version: 1,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-agency-recording-notice',
    code: 'agency-recording-notice',
    title: 'Recording notice — must precede any collection of personal information (agency internal policy)',
    regulator: 'AGENCY',
    citation: 'Agency Compliance Policy CP-07 §2 (synthetic — internal policy placeholder)',
    applies_to: ['MA', 'PDP', 'MEDIGAP'],
    summary:
      'SYNTHETIC internal policy used to exercise the under-restrictive direction. v1 required agents to state that the call is recorded; v2 (effective 2026-10-01) additionally requires the notice to be delivered before any personal information is collected, and to name the retention period.',
    source_url: '',
    versions: [
      v('agency-recording-notice', {
        version: 1,
        status: 'in_force',
        effective_from: '2024-01-15',
        effective_to: '2026-09-30',
        change_classification: 'INITIAL',
        clause_text:
          '[Agency CP-07 v1, synthetic] Agents must state that the call is recorded for quality and compliance purposes.',
        summary: 'State that the call is recorded.',
        params: { notice_required: true, before_pii: false, names_retention: false },
        disputed: false,
        dispute_note: '',
        source_url: '',
      }),
      v('agency-recording-notice', {
        version: 2,
        status: 'in_force',
        effective_from: '2026-10-01',
        effective_to: null,
        change_classification: 'ADDS_REQUIREMENT',
        clause_text:
          '[Agency CP-07 v2, synthetic] Agents must state that the call is recorded, before collecting any personal information, and must name the retention period aligned to 42 CFR 422.2274(g).',
        summary: 'Notice must precede PII collection and name the retention period.',
        params: { notice_required: true, before_pii: true, names_retention: true },
        disputed: false,
        dispute_note: '',
        source_url: '',
      }),
    ],
    in_force_version: 1,
    dependents: 0,
    contracts: [],
  },
  // ---------------------------------------------------------------- generated from rules/*.yaml (round 2)
  // Court and agency actions that change what is enforceable: vacated versions,
  // deferred provisions, and a proposal awaiting a vote. Text mirrors the YAML corpus.
  {
    id: 'rule-agent-broker-compensation',
    code: 'agent-broker-compensation',
    title: 'Agent/broker compensation — FMV caps, renewal, referral fees, administrative payments',
    regulator: 'CMS',
    citation: '42 CFR 422.2274(a), (c)-(f); 423.2274(a), (c)-(f)',
    applies_to: ['MA', 'PDP'],
    summary:
      'How much an MA plan or Part D sponsor may pay an independent agent or broker. The CY2025 rule (89 FR 30448) rewrote it: administrative payments counted as compensation, a fixed fee, and a ban on some contract terms. A court stayed the rewrite on 2024-07-03 and vacated it on 2025-08-18; the government did not appeal. The pre-CY2025 text governs. eCFR still prints the vacated text (checked 2026-09-23), so a tool that reads eCFR alone reads a rule that is not the law. CMS republishes the fair-market-value (FMV) caps each year by memo.',
    source_url: '',
    versions: [
      v('agent-broker-compensation', {
        version: 1,
        status: 'in_force',
        effective_from: '2023-09-30',
        effective_to: '2026-09-30',
        change_classification: 'INITIAL',
        clause_text:
          "[paraphrase of 42 CFR 422.2274(a), (d)-(f) as in effect before the CY2025 rule, per the CMS CY2027 compensation memo] Initial-year compensation to an independent agent or broker at or below fair market value (FMV); renewal compensation at most 50% of FMV; referral/finder's fees limited to amounts CMS publishes; administrative payments are not counted as compensation. FMV amounts are published yearly by memo.",
        summary:
          'Pre-CY2025 compensation text. FMV amounts for CY2024–CY2026 are not encoded (not re-read in this pass).',
        params: { renewal_max_pct_of_fmv: 50, admin_payments_counted_as_comp: false },
        disputed: false,
        dispute_note: '',
        source_url: '',
        sources: [
          {
            authority: 'primary',
            cite: "CMS memo, Contract Year 2027 Agent and Broker Compensation Rates, Referral/Finder's Fees, Submissions, and Training and Testing Requirements (2026-06-01) — copy hosted by Ritter; cms.gov original not located",
            url: 'https://ritterim.com/documents/cms-memos/memo-agent-broker-compensation-and-training-and-testing-requirements-cy2027.pdf',
            reading: 'The pre-CY2025 text of 422.2274(a), (c), (d), (e) "remains in effect until further notice".',
          },
        ],
      }),
      v('agent-broker-compensation', {
        version: 2,
        status: 'vacated',
        effective_from: '2024-10-01',
        effective_to: null,
        change_classification: 'TIGHTENS',
        clause_text:
          '[eCFR 42 CFR 422.2274(e)(2), still printed 2026-09-23, quoted] "Beginning with contract year 2025, administrative payments are included in the calculation of enrollment-based compensation." [paraphrase] With the rest of the CY2025 amendments to 422.2274(a), (c), (d) and (e): a fixed renewal amount and a ban on contract terms that could steer agents.',
        summary:
          'CY2025 rewrite (89 FR 30448). Stayed 2024-07-03; vacated 2025-08-18 by the N.D. Tex. in Americans for Beneficiary Choice v. HHS, No. 4:24-cv-00439-O (with Council for Medicare Choice v. HHS, No. 4:24-cv-00446-O); not appealed. Never took effect. eCFR still prints the text (checked 2026-09-23).',
        params: {
          admin_payments_counted_as_comp: true,
          contract_terms_ban: true,
          vacatur: {
            stayed_on: '2024-07-03',
            vacated_on: '2025-08-18',
            court: 'N.D. Tex.',
            case: 'Americans for Beneficiary Choice v. HHS, No. 4:24-cv-00439-O; Council for Medicare Choice v. HHS, No. 4:24-cv-00446-O',
            appealed: false,
            cfr_text_still_printed: true,
            checked_on: '2026-09-23',
          },
        },
        disputed: false,
        dispute_note: '',
        source_url: '',
        sources: [
          {
            authority: 'primary',
            cite: 'CMS CY2027 compensation memo (2026-06-01): the court vacated the CY2025 amendments to 422.2274(a), (c), (d), (e); the government did not appeal',
            url: 'https://ritterim.com/documents/cms-memos/memo-agent-broker-compensation-and-training-and-testing-requirements-cy2027.pdf',
            reading: '',
          },
          {
            authority: 'primary',
            cite: 'eCFR 42 CFR 422.2274(e)(2) — still prints the vacated text (checked 2026-09-23)',
            url: 'https://www.ecfr.gov/current/title-42/section-422.2274',
            reading: '',
          },
          {
            authority: 'secondary',
            cite: 'Center for Medicare Advocacy, 2025-08-28',
            url: 'https://medicareadvocacy.org/court-strikes-down-key-medicare-marketing-regulations/',
            reading: '',
          },
        ],
      }),
      v('agent-broker-compensation', {
        version: 3,
        status: 'in_force',
        effective_from: '2026-10-01',
        effective_to: null,
        change_classification: 'RESTORES_PRIOR',
        clause_text:
          '[CMS CY2027 compensation memo, 2026-06-01, quoted] "the regulatory language within § 422.2274(a), (c), (d), (e) and § 423.2274(a), (c), (d), (e) that was effective prior to the issuance of the CY 2025 Final Rule remains in effect until further notice." [paraphrase of the memo\'s table] CY2027 FMV, rounded up: MA initial / renewal — national $725 / $363; Connecticut, Pennsylvania, D.C. $816 / $408; California, New Jersey $902 / $451; Puerto Rico, U.S. Virgin Islands $495 / $248. PDP $130 / $65. Referral fees: MA $100, PDP $25. Initial year at or below FMV; renewal at most 50% of FMV.',
        summary:
          'The vacatur is final and the pre-CY2025 text governs, with the CY2027 caps. Administrative payments are not counted as compensation.',
        params: {
          contract_year: 2027,
          renewal_max_pct_of_fmv: 50,
          admin_payments_counted_as_comp: false,
          fmv_initial: { national: 725, CT_PA_DC: 816, CA_NJ: 902, PR_USVI: 495 },
          fmv_renewal: { national: 363, CT_PA_DC: 408, CA_NJ: 451, PR_USVI: 248 },
          pdp_initial: 130,
          pdp_renewal: 65,
          referral_cap_ma: 100,
          referral_cap_pdp: 25,
        },
        disputed: false,
        dispute_note: '',
        source_url: '',
        sources: [
          {
            authority: 'primary',
            cite: 'CMS CY2027 compensation memo (2026-06-01), FMV table and vacatur paragraph',
            url: 'https://ritterim.com/documents/cms-memos/memo-agent-broker-compensation-and-training-and-testing-requirements-cy2027.pdf',
            reading: '',
          },
          {
            authority: 'primary',
            cite: 'eCFR 42 CFR 422.2274 (prints the vacated CY2025 text; read with the memo)',
            url: 'https://www.ecfr.gov/current/title-42/section-422.2274',
            reading: '',
          },
        ],
      }),
    ],
    in_force_version: null,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-tpmo-data-sharing-consent',
    code: 'tpmo-data-sharing-consent',
    title: 'TPMO-to-TPMO sharing of beneficiary data needs prior express written consent, one recipient at a time',
    regulator: 'CMS',
    citation: '42 CFR 422.2274(g)(4); 423.2274(g)(4)',
    applies_to: ['MA', 'PDP'],
    summary:
      "A TPMO may pass beneficiary data collected for marketing or enrollment to another TPMO only with the beneficiary's prior express written consent, given through a disclosure that lists each recipient and lets the beneficiary accept or reject each one. Challenged in the same case that vacated the CY2025 compensation rewrite; this paragraph was left in place. Pair it with tcpa-pewc-one-to-one: the FCC's similar one-to-one consent rule was vacated. Similar ideas, different regulators, opposite outcomes.",
    source_url: '',
    versions: [
      v('tpmo-data-sharing-consent', {
        version: 1,
        status: 'in_force',
        effective_from: '2024-10-01',
        effective_to: null,
        change_classification: 'INITIAL',
        clause_text:
          '[eCFR 42 CFR 422.2274(g)(4), 2026-09-23, quoted] "Beginning October 1, 2024, personal beneficiary data collected by a TPMO for marketing or enrolling them into an MA plan may only be shared with another TPMO when prior express written consent is given by the beneficiary. Prior express written consent from the beneficiary to share the data and be contacted for marketing or enrollment purposes must be obtained through a clear and conspicuous disclosure that lists each entity receiving the data and allows the beneficiary to consent or reject to the sharing of their data with each individual TPMO."',
        summary:
          'In force since 2024-10-01. A blanket "our partners" consent, or a link-out partner list without a choice per partner, does not meet it.',
        params: { per_recipient_consent: true, recipients_must_be_listed: true, blanket_partner_consent: 'prohibited' },
        disputed: false,
        dispute_note: '',
        source_url: '',
        sources: [
          {
            authority: 'primary',
            cite: 'eCFR 42 CFR 422.2274(g)(4), checked 2026-09-23',
            url: 'https://www.ecfr.gov/current/title-42/section-422.2274',
            reading: '',
          },
          {
            authority: 'preamble',
            cite: '91 FR 17449 (CY2027 preamble cites (g)(4) as a protection still in place)',
            url: 'https://www.federalregister.gov/documents/2026/04/06/2026-06600/',
            reading: '',
          },
          {
            authority: 'secondary',
            cite: 'Healthcare Dive, 2024-07-10 (the stay did not reach the consent requirement)',
            url: 'https://www.healthcaredive.com/news/judge-pauses-cms-broker-compensation-cap-rule/720879/',
            reading: '',
          },
        ],
      }),
    ],
    in_force_version: null,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-tcpa-pewc-one-to-one',
    code: 'tcpa-pewc-one-to-one',
    title: 'TCPA prior express written consent — the one-to-one amendment (vacated)',
    regulator: 'FCC',
    citation: '47 CFR 64.1200(f)(9)',
    applies_to: ['MA', 'PDP', 'MEDIGAP', 'LIFE'],
    summary:
      'The FCC\'s 2023 amendment would have limited prior express written consent for autodialed or prerecorded telemarketing to one seller at a time, for calls "logically and topically associated" with the consent. The 11th Circuit vacated it on 2025-01-24, three days before it was due to take effect; the FCC removed the text (90 FR 42137, 2025-08-29). The earlier definition governs. A lead form written for one-to-one consent is not wrong, but it cites a rule that never took effect. CMS\'s own one-recipient-at-a-time rule for TPMO data sharing (tpmo-data-sharing-consent) is separate and in force.',
    source_url: '',
    versions: [
      v('tcpa-pewc-one-to-one', {
        version: 1,
        status: 'in_force',
        effective_from: '2023-09-30',
        effective_to: null,
        change_classification: 'INITIAL',
        clause_text:
          '[paraphrase of 47 CFR 64.1200(f)(9) as restored by 90 FR 42137] An agreement in writing, bearing the signature of the person called, that clearly authorizes the seller to deliver telemarketing calls using an autodialer or an artificial or prerecorded voice, and includes the number to be called and a disclosure that consent is not a condition of purchase.',
        summary: 'The prior express written consent definition in force. No one-seller limit.',
        params: { one_to_one: false },
        disputed: false,
        dispute_note: '',
        source_url: '',
        sources: [
          {
            authority: 'primary',
            cite: '90 FR 42137 (2025-08-29): FCC removes the vacated one-to-one text, effective the same day',
            url: 'https://www.federalregister.gov/citation/90-FR-42137',
            reading: '',
          },
        ],
      }),
      v('tcpa-pewc-one-to-one', {
        version: 2,
        status: 'vacated',
        effective_from: '2025-01-27',
        effective_to: null,
        change_classification: 'TIGHTENS',
        clause_text:
          "[paraphrase of the FCC's 2023 Second Report and Order amendment to 64.1200(f)(9)] Consent covers one identified seller at a time, and calls must be logically and topically associated with the interaction in which the consumer gave consent.",
        summary:
          'Vacated by the 11th Circuit on 2025-01-24 (Insurance Marketing Coalition Ltd. v. FCC, No. 24-10277; mandate 2025-04-30) before it took effect. Text removed by 90 FR 42137 (2025-08-29).',
        params: {
          one_to_one: true,
          logically_topically_associated: true,
          vacatur: {
            vacated_on: '2025-01-24',
            court: '11th Cir.',
            case: 'Insurance Marketing Coalition Ltd. v. FCC, No. 24-10277',
            mandate_on: '2025-04-30',
            cfr_text_removed_by: '90 FR 42137 (2025-08-29)',
            cfr_text_still_printed: false,
          },
        },
        disputed: false,
        dispute_note: '',
        source_url: '',
        sources: [
          {
            authority: 'primary',
            cite: 'Insurance Marketing Coalition Ltd. v. FCC, No. 24-10277 (11th Cir. Jan. 24, 2025); text removed by 90 FR 42137 (2025-08-29)',
            url: 'https://www.federalregister.gov/citation/90-FR-42137',
            reading: '',
          },
        ],
      }),
    ],
    in_force_version: null,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-tcpa-consent-revocation',
    code: 'tcpa-consent-revocation',
    title: 'TCPA — honoring revocation of consent for robocalls and robotexts',
    regulator: 'FCC',
    citation: '47 CFR 64.1200(a)(10)-(12), (d)(3)',
    applies_to: ['MA', 'PDP', 'MEDIGAP', 'LIFE'],
    summary:
      'A consumer may revoke consent to robocalls and robotexts by any reasonable means; the caller must honor it within ten business days. In force since 2025-04-11, except the "revoke-all" clause for informational messages, whose compliance date the FCC\'s Consumer and Governmental Affairs Bureau moved to 2027-01-31 (DA 26-12). The FCC votes on a rewrite on 2026-09-30 (v2, a draft): a proposal with a vote date and no effective date yet.',
    source_url: '',
    versions: [
      v('tcpa-consent-revocation', {
        version: 1,
        status: 'in_force',
        effective_from: '2025-04-11',
        effective_to: null,
        change_classification: 'INITIAL',
        clause_text:
          '[paraphrase of 47 CFR 64.1200(a)(10)-(12) and (d)(3), eCFR] Consent may be revoked by any reasonable method, including replying "stop", "quit", "end", "revoke", "opt out", "cancel" or "unsubscribe" to a text. A revocation is honored within a reasonable time, not more than ten business days; the same limit applies to company-specific do-not-call requests. One confirmation text with no marketing, sent within five minutes, is presumed permissible. [DA 26-12, quoting 64.1200(a)(10)] "[i]f a called party uses any [reasonable] method to revoke consent, that consent is considered definitively revoked and the caller may not send additional robocalls and robotexts."',
        summary:
          'In force from 2025-04-11. The revoke-all clause for informational messages is deferred to 2027-01-31.',
        params: {
          honor_within_business_days: 10,
          confirmation_text_presumed_ok_minutes: 5,
          keywords: ['stop', 'quit', 'end', 'revoke', 'opt out', 'cancel', 'unsubscribe'],
          exclusive_method_allowed: false,
        },
        disputed: false,
        dispute_note: '',
        source_url: '',
        sources: [
          {
            authority: 'primary',
            cite: 'eCFR 47 CFR 64.1200(a)(10)-(12), (d)(3)',
            url: 'https://www.ecfr.gov/current/title-47/section-64.1200',
            reading: '',
          },
          {
            authority: 'primary',
            cite: 'DA 26-12, Order (CGB, 2026-01-06): waiver of the revoke-all clause extended to 2027-01-31',
            url: 'https://docs.fcc.gov/public/attachments/DA-26-12A1.pdf',
            reading: '',
          },
        ],
        deferrals: [
          {
            provision:
              'Revoke-all: a revocation made in response to one type of informational message applies to all future robocalls and robotexts from that caller on unrelated matters (64.1200(a)(10), in part)',
            deferred_to: '2027-01-31',
            source: 'DA 26-12 (CGB, adopted and released 2026-01-06); earlier waiver 40 FCC Rcd 2395 (to 2026-04-11)',
          },
        ],
      }),
      v('tcpa-consent-revocation', {
        version: 2,
        status: 'proposed',
        effective_from: null,
        effective_to: null,
        change_classification: 'MODIFIES',
        clause_text:
          '[paraphrase of the draft Report and Order and FNPRM, FCC-CIRC 2609-05, and its draft rule text] Callers may designate an exclusive means to revoke consent (a key-press, the seven keywords, or a designated website or number) if they disclose it clearly on each call and text. A revocation of an informational message may be treated as specific to that category. A revocation in response to a marketing call or text revokes consent to all future marketing from that caller. Ten business days retained; the FNPRM asks about seven. Effective 30 days after Federal Register publication.',
        summary:
          'Draft for the FCC\'s 2026-09-30 open meeting. Not law. A secondary source described it as adopted on 2026-09-09; the primary draft shows blank adoption dates and "tentative consideration" on 2026-09-30. Re-check on 2026-10-01.',
        params: {
          honor_within_business_days: 10,
          exclusive_method_allowed: true,
          marketing_revocation_scope: 'all_marketing',
          informational_revocation_scope: 'category',
          effective_rule: '30 days after Federal Register publication; supersedes the 2027-01-31 deferral',
        },
        disputed: false,
        dispute_note: '',
        source_url: '',
        sources: [
          {
            authority: 'primary',
            cite: 'FCC-CIRC 2609-05 draft (DOC-424844A1), released 2026-09-09',
            url: 'https://docs.fcc.gov/public/attachments/DOC-424844A1.pdf',
            reading: '',
          },
          {
            authority: 'secondary',
            cite: 'Covington Global Policy Watch, 2026-09',
            url: 'https://www.globalpolicywatch.com/2026/09/fcc-releases-draft-rules-and-proposals-on-tcpa-consent-revocation/',
            reading: '',
          },
        ],
        vote_date: '2026-09-30',
      }),
    ],
    in_force_version: null,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-soa-all-personal-marketing-appointments',
    code: 'soa-all-personal-marketing-appointments',
    title: 'Scope of Appointment before every personal marketing appointment, inbound and unscheduled included',
    regulator: 'CMS',
    citation: '42 CFR 422.2264(c)(3)(i), (c)(3)(iii)(A)-(B); 422.2274(b)(3), (c)(9)(ii); 423 parallels',
    applies_to: ['MA', 'PDP'],
    summary:
      'The hidden tightening inside the CY2027 SOA relief. Everyone read "the 48-hour wait is gone" (soa-48h-wait). CMS also removed the word "scheduled" from 422.2264(c)(3)(i): from 2026-10-01 an SOA must be agreed and recorded before every personal marketing appointment, whoever started the contact — outbound, inbound, walk-ins, unscheduled calls, web chats and web forms. CMS describes the change as removing ambiguity; an inbound script that skips the SOA is under-restrictive either way.',
    source_url: '',
    versions: [
      v('soa-all-personal-marketing-appointments', {
        version: 1,
        status: 'in_force',
        effective_from: '2023-09-30',
        effective_to: '2026-09-30',
        change_classification: 'INITIAL',
        clause_text:
          '[paraphrase of the pre-CY2027 text as the CY2027 preamble describes it, 91 FR 17456] The plan (or agent or broker) agrees upon and records the Scope of Appointment before a "scheduled" personal marketing appointment; 422.2274(b)(3) required it "prior to meeting with potential enrollees".',
        summary: 'SOA tied to scheduled personal marketing appointments.',
        params: { soa_required_for: 'scheduled_personal_marketing_appointments', includes_inbound: false },
        disputed: false,
        dispute_note: '',
        source_url: '',
        sources: [
          {
            authority: 'preamble',
            cite: '91 FR 17456 (CY2027 preamble describing the text it amends)',
            url: 'https://www.federalregister.gov/documents/2026/04/06/2026-06600/',
            reading: '',
          },
        ],
      }),
      v('soa-all-personal-marketing-appointments', {
        version: 2,
        status: 'in_force',
        effective_from: '2026-10-01',
        effective_to: null,
        change_classification: 'TIGHTENS',
        clause_text:
          '[eCFR 42 CFR 422.2264(c)(3)(i), 2026-09-23, quoted] "Prior to the personal marketing appointment, the MA plan (or agent or broker, as applicable) must agree upon and record the Scope of Appointment with the beneficiary(ies). The Scope of Appointment must be in writing for in-person personal marketing appointments." [CY2027 preamble, 91 FR 17459, quoted; it describes the proposal CMS finalized] "an SOA would be required for plan/agent/broker- initiated outbound contact and for beneficiary-initiated inbound contact (including walk-ins, unscheduled calls and web-based chats, and web-based forms)". [paraphrase of (c)(3)(iii)(A)-(B)] An SOA is valid for 12 months; additional lines of business need a separate SOA.',
        summary:
          'SOA before every personal marketing appointment, inbound and unscheduled included. Written for in-person appointments. Valid 12 months.',
        params: {
          soa_required_for: 'all_personal_marketing_appointments',
          includes_inbound: true,
          validity_months: 12,
          written_if_in_person: true,
        },
        disputed: false,
        dispute_note: '',
        source_url: '',
        regulation_effective: '2026-06-01',
        sources: [
          {
            authority: 'primary',
            cite: 'eCFR 42 CFR 422.2264(c)(3)(i), (c)(3)(iii)(A)-(B), checked 2026-09-23',
            url: 'https://www.ecfr.gov/current/title-42/section-422.2264',
            reading: '',
          },
          {
            authority: 'preamble',
            cite: '91 FR 17456, 17459 (CY2027 final rule preamble)',
            url: 'https://www.federalregister.gov/documents/2026/04/06/2026-06600/',
            reading: '',
          },
        ],
      }),
    ],
    in_force_version: null,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-fl-telesolicitation-hours-frequency',
    code: 'fl-telesolicitation-hours-frequency',
    title: 'Florida — calling hours 8 a.m. to 8 p.m. and at most 3 calls in 24 hours on the same subject',
    regulator: 'FL',
    citation: 'Fla. Stat. 501.616(6)(a)-(b); 501.604 (the exemptions do not reach 501.616(6))',
    applies_to: ['MA', 'PDP', 'MEDIGAP', 'LIFE'],
    summary:
      "The fictional agency operates in several states, Florida among them, so Florida's own calling limits apply to its calls into Florida. Florida's Telemarketing Act exempts licensed insurance agents from most of Part IV, \"except ss. 501.608 and 501.616(6) and (7)\", so the calling-hours and call-frequency limits reach them. The window ends at 8 p.m. in the called person's time zone, an hour earlier than the federal TCPA limit (9 p.m.): two rules, and the stricter one decides. Dialer logs can be checked mechanically.",
    source_url: '',
    versions: [
      v('fl-telesolicitation-hours-frequency', {
        version: 1,
        status: 'in_force',
        effective_from: '2021-07-01',
        effective_to: null,
        change_classification: 'INITIAL',
        clause_text:
          '[Fla. Stat. 501.616(6), 2026, quoted] no commercial telephone solicitation call "before 8 a.m. or after 8 p.m. local time in the called person\'s time zone"; no "more than three commercial telephone solicitation phone calls from any number to a person over a 24-hour period on the same subject matter or issue, regardless of the phone number used to make the call." [501.604, quoted] the exemptions apply "except ss. 501.608 and 501.616(6) and (7)".',
        summary: '8 a.m.–8 p.m. called-party time; at most 3 calls per 24 hours on the same subject.',
        params: {
          earliest_local: '08:00',
          latest_local: '20:00',
          max_calls_per_24h_same_subject: 3,
          federal_tcpa_latest_local: '21:00',
        },
        disputed: true,
        dispute_note:
          'Question for counsel: the reach over interstate calls (calls from Florida to other states; calls into Florida) was not verified, nor whether a callback the beneficiary asked for is a "commercial telephone solicitation". The enforcing agency was not confirmed.',
        source_url: '',
        sources: [
          {
            authority: 'primary',
            cite: 'Fla. Stat. 501.616 (2026)',
            url: 'http://www.leg.state.fl.us/statutes/index.cfm?App_mode=Display_Statute&URL=0500-0599/0501/Sections/0501.616.html',
            reading: '',
          },
          {
            authority: 'primary',
            cite: 'Fla. Stat. 501.604 (2026)',
            url: 'http://www.leg.state.fl.us/statutes/index.cfm?App_mode=Display_Statute&URL=0500-0599/0501/Sections/0501.604.html',
            reading: '',
          },
          {
            authority: 'primary',
            cite: 'CS/SB 1120 (2021), ch. 2021-185, effective 2021-07-01',
            url: 'https://www.flsenate.gov/Session/Bill/2021/1120',
            reading: '',
          },
        ],
      }),
    ],
    in_force_version: null,
    dependents: 0,
    contracts: [],
  },
  {
    id: 'rule-tcpa-ai-generated-voice',
    code: 'tcpa-ai-generated-voice',
    title:
      'TCPA — an AI-generated voice is an "artificial or prerecorded voice" (FCC 24-17); AI-call disclosure proposed (FCC 24-84)',
    regulator: 'FCC',
    citation: '47 U.S.C. 227(b)(1); 47 CFR 64.1200(a)(1)-(3), (b)(1)-(3); FCC 24-17 (CG Docket No. 23-362)',
    applies_to: ['MA', 'PDP', 'MEDIGAP', 'LIFE'],
    summary:
      'The FCC confirmed in February 2024 that the TCPA\'s limits on calls using an "artificial or prerecorded voice" cover AI technologies that generate human voices, including voice cloning. An outbound call placed with an AI voice therefore needs the called party\'s prior express consent, and prior express written consent when it markets or sells; the message must identify the caller at the start, give a call-back number, and, for telemarketing, offer an automated opt-out. A live agent choosing what the AI voice says does not take the call outside the rule. The ruling is about calls an AI voice initiates; it does not address an AI voice answering inbound calls. A separate proposal (FCC 24-84) would add an AI disclosure at consent and at the start of each call; it has not been adopted. Whether an agency places outbound calls with an AI voice is a deployment fact this repository cannot see; this rule matters the day one is piloted.',
    source_url: '',
    versions: [
      v('tcpa-ai-generated-voice', {
        version: 1,
        status: 'in_force',
        effective_from: '2024-02-08',
        effective_to: null,
        change_classification: 'INITIAL',
        clause_text:
          '[FCC 24-17 para. 2, quoted] "we confirm that the TCPA\'s restrictions on the use of \'artificial or prerecorded voice\' encompass current AI technologies that generate human voices." [para. 5, paraphrase] Callers must obtain prior express consent before a call that uses an artificial or prerecorded voice simulated or generated through AI; voice cloning is covered. [n. 13, paraphrase] If the call introduces an advertisement or is telemarketing, prior express written consent is required (64.1200(a)(2), (3)). [para. 8, paraphrase] A live agent selecting the messages does not remove the call from the prohibition. [para. 9, paraphrase] The identification, disclosure and opt-out requirements of 64.1200(b) apply to "any AI technology that initiates any outbound telephone call using an artificial or prerecorded voice to consumers." [47 CFR 64.1200(b)(1), quoted] "At the beginning of the message, state clearly the identity of the business, individual, or other entity that is responsible for initiating the call." [64.1200(b)(3), paraphrase] Telemarketing messages provide an automated voice or key-press opt-out, with instructions, within two seconds of the identification; using it records the number on the caller\'s do-not-call list and ends the call.',
        summary:
          'In force since 2024-02-08. An outbound AI-voice call is a robocall: consent first (written consent for sales and marketing), identify the caller at the start, give a call-back number, offer an automated opt-out on telemarketing calls.',
        params: {
          synthetic_voice_is_artificial_voice: true,
          live_agent_selecting_messages_exempts: false,
          consent_required: 'prior_express_consent',
          consent_required_if_telemarketing: 'prior_express_written_consent',
          identify_caller_at_start: true,
          callback_number_required: true,
          automated_opt_out_within_seconds: 2,
          scope: 'outbound_calls_initiated',
          ai_disclosure_required: false,
        },
        disputed: false,
        dispute_note: '',
        source_url: '',
        sources: [
          {
            authority: 'primary',
            cite: 'FCC 24-17, Declaratory Ruling, CG Docket No. 23-362 (adopted 2024-02-02, released 2024-02-08), paras. 2, 5, 8, 9, 11',
            url: 'https://docs.fcc.gov/public/attachments/FCC-24-17A1.pdf',
            reading: '',
          },
          {
            authority: 'primary',
            cite: 'eCFR 47 CFR 64.1200(a)(2)-(3), (b)(1)-(3), (f)(9), read 2026-09-30 (up to date as of 2026-09-25)',
            url: 'https://www.ecfr.gov/current/title-47/section-64.1200',
            reading: '',
          },
        ],
      }),
      v('tcpa-ai-generated-voice', {
        version: 2,
        status: 'proposed',
        // No final rule and no vote scheduled, so no date to apply from and no vote_date.
        effective_from: null,
        effective_to: null,
        change_classification: 'ADDS_REQUIREMENT',
        clause_text:
          '[paraphrase of the proposed rule text, FCC 24-84, 89 FR 73321] Define an "AI-generated call" as an outbound call that uses computational technology or machine learning, including predictive algorithms and large language models, to produce voice or text content (proposed 64.1200(f)(20)). When obtaining consent, callers must clearly and conspicuously disclose that they intend to use AI-generated voice or text (proposed (a)(13)); written consent for AI-generated calls must say so and the signer must specifically agree (proposed (f)(9)(i)(C)). Each artificial or prerecorded voice message must disclose at the beginning whether the call uses an AI voice (proposed (b)(1)). Calls by people with speech or hearing disabilities using AI voice technology, with no telemarketing, would be exempt (proposed (a)(3)(vi), (a)(9)(v)).',
        summary:
          'Proposed 2024-08-08 (published 2024-09-10). Not law. If adopted, existing consent language on lead forms would need an AI disclosure before an AI voice could call on it.',
        params: {
          ai_disclosure_at_consent: true,
          ai_disclosure_at_call_start: true,
          written_consent_must_name_ai: true,
          disability_exemption_non_telemarketing: true,
        },
        disputed: false,
        dispute_note: '',
        source_url: '',
        vote_date: null,
        sources: [
          {
            authority: 'primary',
            cite: 'FCC 24-84, Notice of Proposed Rulemaking, CG Docket No. 23-362; 89 FR 73321 (2024-09-10), FR Doc. 2024-19028, proposed rule text',
            url: 'https://www.federalregister.gov/documents/2024/09/10/2024-19028/implications-of-artificial-intelligence-technologies-on-protecting-consumers-from-unwanted-robocalls',
            reading: '',
          },
        ],
      }),
    ],
    in_force_version: null,
    dependents: 0,
    contracts: [],
  },
];
