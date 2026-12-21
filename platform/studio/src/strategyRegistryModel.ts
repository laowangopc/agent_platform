/** Pure helpers for the strategy registry page; the server remains the authority for every decision. */
export type Row = Record<string, any>;
export type StrategyAction = 'submit' | 'review' | 'activate' | 'retire';

export const strategyStatusNames: Record<string, string> = {
 DRAFT: '草稿', REVIEW: '待另一人复核', APPROVED: '已批准并签名', REJECTED: '已退回', RETIRED: '已退役'
};
/** Versions approved before 2026-12-21 carry an HMAC signature: readable, not offline-verifiable, not activatable. */
export function legacySignature(version: Row | undefined): boolean { return version?.signed === true && version?.signatureAlgorithm === 'HMAC-SHA256'; }
/** Signed with a key that is neither the current one nor still trusted after a rotation: approve a new version. */
export function untrustedSignature(version: Row | undefined): boolean { return legacySignature(version) || (version?.signed === true && version?.keyStatus === 'untrusted'); }
export function signatureLabel(version: Row | undefined): {text: string; tone: 'green' | 'gold' | 'orange' | 'default'} {
 if (version?.signed !== true) return {text: '未签名', tone: 'default'};
 if (legacySignature(version)) return {text: '旧 HMAC 签名，需重新审批', tone: 'orange'};
 if (version.keyStatus === 'untrusted') return {text: '签名密钥已停用，需重新审批', tone: 'orange'};
 if (version.keyStatus === 'retired') return {text: '旧密钥签名（过渡期内可用）', tone: 'gold'};
 return {text: '已签名（可离线核验）', tone: 'green'};
}
export const activationOperationNames: Record<string, string> = {ACTIVATE: '启用', ROLLBACK: '回滚'};

function rolesOf(who: Row | undefined): string[] { return Array.isArray(who?.roles) ? who!.roles.filter((role: unknown) => typeof role === 'string') : []; }

/** Same conditions as StrategyRegistryService.transition/activate (ADMIN satisfies any role check there);
 * shown only as button availability. */
export function strategyActions(version: Row | undefined, who: Row | undefined, activeVersion?: string | null): StrategyAction[] {
 if (!version) return [];
 const roles = rolesOf(who), subject = String(who?.subject ?? '');
 const builder = roles.includes('BUILDER'), admin = roles.includes('ADMIN');
 const manage = (builder || admin) && (version.owner === subject || admin);
 const out: StrategyAction[] = [];
 if (version.status === 'DRAFT' && manage) out.push('submit');
 if (version.status === 'REVIEW' && (roles.includes('REVIEWER') || admin) && !selfReview(version, subject)) out.push('review');
 if (version.status === 'APPROVED' && version.signed === true && !untrustedSignature(version) && (roles.includes('OPERATOR') || admin) && version.version !== activeVersion) out.push('activate');
 if (version.status === 'APPROVED' && manage && version.version !== activeVersion) out.push('retire');
 return out;
}

/** Owner, creator and submitter may not review, administrators included. */
export function selfReview(version: Row, subject: string): boolean {
 return !!subject && [version.owner, version.createdBy, version.review?.submittedBy].includes(subject);
}

export function canRegister(who: Row | undefined): boolean { const roles = rolesOf(who); return roles.includes('BUILDER') || roles.includes('ADMIN'); }
export function canActivate(who: Row | undefined): boolean { const roles = rolesOf(who); return roles.includes('OPERATOR') || roles.includes('ADMIN'); }

/** The version a rollback would activate: the active version's rollbackTo, when registered. */
export function rollbackTarget(detail: Row | undefined): Row | undefined {
 const versions: Row[] = Array.isArray(detail?.versions) ? detail!.versions : [];
 const active = versions.find(row => row.version === detail?.activeVersion);
 if (!active?.rollbackTo) return undefined;
 return versions.find(row => row.version === active.rollbackTo);
}

/** Converts a browser datetime-local value to an ISO-8601 UTC instant; blank stays blank. */
export function instantFromLocal(value: string | undefined): string {
 const text = String(value ?? '').trim();
 if (!text) return '';
 const parsed = new Date(text);
 if (Number.isNaN(parsed.getTime())) throw new Error('时间格式无效，请重新选择');
 return parsed.toISOString().replace('.000Z', 'Z');
}

export interface RegisterDraft { source: 'package' | 'config'; packageRef?: string; config?: unknown; effectiveFrom?: string; effectiveTo?: string; rollbackTo?: string; owner?: string }

/** Builds the POST /strategies body with only the keys the server accepts. */
export function registerBody(draft: RegisterDraft): Row {
 const body: Row = {};
 if (draft.source === 'package') {
  const ref = String(draft.packageRef ?? ''), at = ref.lastIndexOf('@');
  if (at <= 0 || at === ref.length - 1) throw new Error('请选择已发布的应用版本');
  body.fromPackage = {packageId: ref.slice(0, at), version: ref.slice(at + 1)};
 } else {
  if (!draft.config || typeof draft.config !== 'object' || Array.isArray(draft.config)) throw new Error('请填写策略配置');
  body.config = draft.config;
 }
 const from = instantFromLocal(draft.effectiveFrom);
 if (!from) throw new Error('请填写生效开始时间');
 body.effectiveFrom = from;
 const to = instantFromLocal(draft.effectiveTo);
 if (to) {
  if (Date.parse(to) <= Date.parse(from)) throw new Error('生效结束时间须晚于开始时间');
  body.effectiveTo = to;
 }
 if (String(draft.rollbackTo ?? '').trim()) body.rollbackTo = String(draft.rollbackTo).trim();
 if (String(draft.owner ?? '').trim()) body.owner = String(draft.owner).trim();
 return body;
}

/** Review body: a rejection must carry a reason, an approval may carry a note. */
export function reviewBody(decision: string, text: string, expectedRevision: number): Row {
 const value = String(text ?? '').trim();
 if (decision === 'approve') return value ? {expectedRevision, decision, note: value} : {expectedRevision, decision};
 if (decision === 'reject') { if (!value) throw new Error('退回时须填写原因'); return {expectedRevision, decision, reason: value}; }
 throw new Error('请选择批准或退回');
}

export function requiredText(value: string | undefined, label: string): string {
 const text = String(value ?? '').trim();
 if (!text) throw new Error('请填写' + label);
 return text;
}

/** Display name from the detail's same-tenant people map; unknown subjects (e.g. a free-text owner) stay as recorded. */
export function personName(detail: Row | undefined, subject: unknown): string {
 const key = String(subject ?? '');
 if (!key) return '—';
 const name = detail?.people && typeof detail.people === 'object' ? detail.people[key] : undefined;
 return typeof name === 'string' && name.trim() ? name : key;
}
