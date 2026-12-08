/**
 * First-class relationships over reference fields (refactor phase 4, slice 4, item 1).
 * A relationship names one reference field on its source object type. Core (RelationshipRules) and the semantic
 * engine's single generator check the same rules; these helpers only keep the editor's choices consistent.
 */
export type Row = Record<string, any>;

export const CARDINALITIES = [
  {value: 'many', label: '多对一：多个源对象可以关联同一个目标'},
  {value: 'one', label: '一对一：每个目标最多被一个源对象关联'},
] as const;

export const CHARACTERISTICS = [
  {value: 'functional', label: '函数性'},
  {value: 'inverseFunctional', label: '反函数性'},
  {value: 'symmetric', label: '对称'},
  {value: 'asymmetric', label: '非对称'},
  {value: 'irreflexive', label: '非自反'},
  {value: 'transitive', label: '可传递'},
] as const;

const NEEDS_SIMPLE = ['functional', 'inverseFunctional', 'asymmetric', 'irreflexive'];

/** Reference fields that can back a relationship: [{source, sourceField, target, label}]. */
export function referenceFields(types: Row[]): {source: string; sourceField: string; target: string; label: string}[] {
  const out: {source: string; sourceField: string; target: string; label: string}[] = [];
  for (const t of types || []) for (const f of t.fields || []) if (f.refType) out.push({source: t.id, sourceField: f.name, target: f.refType, label: (t.name || t.id) + ' · ' + (f.label || f.name) + ' → ' + f.refType});
  return out;
}

/** Reference fields not yet backing a relationship. */
export function availableFields(types: Row[], relationships: Row[]) {
  const used = new Set((relationships || []).map(r => r.source + '.' + r.sourceField));
  return referenceFields(types).filter(f => !used.has(f.source + '.' + f.sourceField));
}

export function newRelationship(types: Row[], relationships: Row[], key: string): Row {
  const field = availableFields(types, relationships).find(f => f.source + '.' + f.sourceField === key);
  if (!field) throw new Error('这个关联字段已经对应一条关系，或不是关联字段');
  const ids = new Set((relationships || []).map(r => r.id));
  let id = field.sourceField, n = 2;
  while (ids.has(id)) id = field.sourceField + n++;
  return {id, label: '', source: field.source, target: field.target, sourceField: field.sourceField, cardinality: 'many', characteristics: []};
}

/** Problems to show before saving; Core and the generator decide finally. */
export function relationshipIssues(types: Row[], relationships: Row[]): string[] {
  const issues: string[] = [];
  const byId = new Map((types || []).map(t => [t.id, t]));
  const ids = new Set<string>();
  for (const r of relationships || []) {
    const name = r.label || r.id;
    if (!/^[A-Za-z][A-Za-z0-9_-]*$/.test(r.id || '')) issues.push(name + '：关系编号需要以英文字母开头，只能包含字母、数字、下划线和连字符');
    if (ids.has(r.id)) issues.push(name + '：关系编号重复');
    ids.add(r.id);
    const field = (byId.get(r.source)?.fields || []).find((f: Row) => f.name === r.sourceField);
    if (!field || field.refType !== r.target) issues.push(name + '：源字段必须是指向目标对象的关联字段');
    const c: string[] = r.characteristics || [];
    if (c.includes('symmetric') && c.includes('asymmetric')) issues.push(name + '：不能同时对称和非对称');
    if (c.includes('transitive') && c.some(x => NEEDS_SIMPLE.includes(x))) issues.push(name + '：可传递时不能同时声明函数性、反函数性、非对称或非自反');
    if ((c.includes('symmetric') || c.includes('transitive')) && r.source !== r.target) issues.push(name + '：对称或可传递的关系两端必须是同一对象类型');
    if (r.inverse && !/^[A-Za-z][A-Za-z0-9_-]*$/.test(r.inverse.id || '')) issues.push(name + '：反向编号不合法');
    if (r.linkObjectType) {
      const refs = (byId.get(r.linkObjectType)?.fields || []).map((f: Row) => f.refType).filter(Boolean).sort();
      if (JSON.stringify(refs) !== JSON.stringify([r.source, r.target].sort())) issues.push(name + '：关联对象类型必须恰好有两个关联字段，分别指向两端');
    }
  }
  return issues;
}

/** The request body for Core's /api/packages/generate-ontology. */
export function generationRequest(pkg: Row) {
  return {packageId: pkg.id, objectTypes: pkg.objectTypes || [], relationships: pkg.relationships || [], turtle: pkg.ontology?.turtle || '', shapes: pkg.ontology?.shapes || ''};
}

/** Engine errors as one readable message. */
export function generationError(result: Row): string {
  const errors: Row[] = result?.errors || [];
  return errors.length ? errors.map(e => e.message || e.code).join('；') : '生成失败，请检查对象模型后重试';
}
