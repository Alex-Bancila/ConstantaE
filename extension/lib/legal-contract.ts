import type { LegalReport } from './types';

/**
 * #99/#100 still publish only the legacy {summary, citations} contract.
 * Keep this adapter disabled until Lucas agrees the real wire examples with Filip.
 * decode() must map backend data into the INTERNAL model in legal-view.ts.
 * Tests inject explicit fixtures; production never reads guessed optional keys.
 *
 * Confirm with Lucas:
 * - section names/envelopes and claim-to-citation association (inline or IDs);
 * - trader/private/unknown classification and each claim/flag's applicability (#80);
 * - legal warnings linked to actual failed trust-check IDs;
 * - #96 policyText availability versus #100 check completion/failure;
 * - a checked empty list versus missing, unreadable or partial findings;
 * - exact original quotations, backend explanations and supporting articles;
 * - language handling, official source URLs, and legacy-field compatibility.
 * If legacy fields are replaced, App.tsx's existing response validator must also
 * be coordinated with the authoritative contract update. Do not guess here.
 * PageData.language already exists; #99 must honour it. Request-language work
 * from the separate photo-summary PR #120 is intentionally not copied here.
 */
export interface LegalReportAdapter { decode(report: LegalReport): unknown }
export const legalReportAdapter: LegalReportAdapter | null = null;
