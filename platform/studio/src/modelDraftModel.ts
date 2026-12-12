/**
 * Drafting an object model from a data source (refactor phase 4, slice 4, item 4).
 * The Worker returns a draft (object types, fields, relationships, each with a preview-only draftSource) plus
 * aggregate data-verification numbers. These helpers decide what a merge adds to the package draft: only new object
 * types, fields and relationships; anything that already exists is never overwritten and is reported instead.
 */
export type Row = Record<string, any>;

export const DRAFTABLE_ADAPTERS = ['postgresql', 'sqlite', 'csv'] as const;

export const SEVERITY = {
  warning: {label: '需要核实', color: 'orange'},
  info: {label: '提示', color: 'blue'},
} as const;

export function draftableConnections(connections: Row[]): Row[] {
  return (connections || []).filter(c => (DRAFTABLE_ADAPTERS as readonly string[]).includes(c.adapter));
}

/** The request body for POST /connections/{id}/draft-model; table names one per line or comma separated. */
export function draftRequest(adapter: string, schema: string, tables: string): Row {
  const body: Row = {};
  if (adapter === 'csv') return body;
  if (schema.trim()) body.schema = schema.trim();
  const names = tables.split(/[\n,，]/).map(x => x.trim()).filter(Boolean);
  if (names.length) body.tables = Array.from(new Set(names));
  return body;
}

function clean<T extends Row>(row: T): T {
  const {draftSource: _source, ...rest} = row;
  return rest as T;
}

/** Relationships the merge can carry: both ends end up in the package and the source field points at the target. */
export function mergeDraft(pkg: Row, draft: Row, pickedTypes: string[], pickedRelationships: string[]) {
  const types: Row[] = (pkg.objectTypes || []).map((t: Row) => ({...t, fields: [...(t.fields || [])]}));
  const relationships: Row[] = [...(pkg.relationships || [])];
  const conflicts: string[] = [];
  const added = {types: 0, fields: 0, relationships: 0};
  const picked = new Set(pickedTypes);
  const finalIds = new Set([...types.map(t => t.id), ...(draft.objectTypes || []).filter((t: Row) => picked.has(t.id)).map((t: Row) => t.id)]);
  for (const draftType of (draft.objectTypes || []).filter((t: Row) => picked.has(t.id))) {
    const fields = (draftType.fields || []).map((f: Row) => {
      const field = clean(f);
      if (field.refType && !finalIds.has(field.refType)) {
        conflicts.push(`${draftType.id}.${field.name}：指向的对象“${field.refType}”没有选入，已作为普通字段合并`);
        const {refType: _ref, ...plain} = field;
        return plain;
      }
      return field;
    });
    const existing = types.find(t => t.id === draftType.id);
    if (!existing) {
      types.push({...clean(draftType), fields});
      added.types++;
      added.fields += fields.length;
      continue;
    }
    const names = new Set((existing.fields || []).map((f: Row) => f.name));
    for (const field of fields) {
      if (names.has(field.name)) conflicts.push(`${draftType.id}.${field.name}：字段已存在，未覆盖`);
      else { existing.fields.push(field); added.fields++; }
    }
    conflicts.push(`${draftType.id}：对象类型已存在，只追加了新字段，名称和说明未覆盖`);
  }
  const predicates = new Set(types.flatMap(t => (t.fields || []).map((f: Row) => f.propertyId || f.name)));
  const ids = new Set(relationships.map(r => r.id)), used = new Set(relationships.map(r => r.source + '.' + r.sourceField));
  for (const r of (draft.relationships || []).filter((x: Row) => pickedRelationships.includes(x.id))) {
    const source = types.find(t => t.id === r.source);
    const field = (source?.fields || []).find((f: Row) => f.name === r.sourceField);
    if (!source || !types.some(t => t.id === r.target) || !field || field.refType !== r.target) {
      conflicts.push(`${r.id}：两端对象或关联字段没有一起选入，关系未合并`);
      continue;
    }
    if (ids.has(r.id) || used.has(r.source + '.' + r.sourceField)) {
      conflicts.push(`${r.id}：关系编号或关联字段已被使用，未覆盖`);
      continue;
    }
    if (predicates.has(r.id) && r.id !== r.sourceField) {
      conflicts.push(`${r.id}：关系编号与已有字段重名，未合并`);
      continue;
    }
    relationships.push(clean(r));
    ids.add(r.id);
    used.add(r.source + '.' + r.sourceField);
    added.relationships++;
  }
  return {objectTypes: types, relationships, added, conflicts};
}

/** Data-verification rows for the preview table, one per source table. */
export function verificationRows(draft: Row): Row[] {
  const profile: Row = draft.profile || {};
  return Object.entries(profile).map(([table, stats]: [string, any]) => {
    const columns: Row = stats.columns || {};
    const worst = Object.entries(columns).reduce((acc: [string, number] | null, [name, c]: [string, any]) => (!acc || c.nullRate > acc[1] ? [name, c.nullRate] : acc), null);
    const orphans = (stats.foreignKeys || []).reduce((sum: number, fk: Row) => sum + (fk.orphans || 0), 0);
    return {
      table, rowCount: stats.rowCount, tenantScoped: !!stats.tenantScoped,
      primaryKey: (stats.primaryKey || []).join('、') || '—',
      primaryKeyUnique: stats.primaryKeyUnique === undefined ? '—' : stats.primaryKeyUnique ? '唯一' : '有重复或空值',
      highestNullRate: worst ? `${worst[0]}：${Math.round(worst[1] * 1000) / 10}%` : '—',
      orphans,
    };
  });
}

export function findingText(f: Row): string {
  const where = f.column ? `${f.table}.${f.column}` : f.table;
  const extra = f.orphans !== undefined ? `（${f.orphans} 行，${Math.round(f.orphanRate * 1000) / 10}%）`
    : f.unparsable !== undefined ? `（${f.unparsable} 行）` : f.renamed ? `（改为 ${f.renamed}）` : f.sourceType ? `（${f.sourceType}）` : '';
  return `${where}：${f.message}${extra}`;
}
