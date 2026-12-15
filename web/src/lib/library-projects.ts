export function groupProjects<T extends {title:string; project?:string; my_review?:unknown}>(
  docs:T[], query:string, review:'all'|'reviewed'|'pending', unassigned:string
) {
  const groups = new Map<string,T[]>();
  const normalize = (s:string) => s.toLowerCase().replace(/台/g,'臺');
  const needle = normalize(query.trim());
  for (const doc of docs) {
    if (review !== 'all' && (review === 'reviewed') !== Boolean(doc.my_review)) continue;
    const project = doc.project || '';
    if (!normalize(doc.title).includes(needle) && !normalize(project || unassigned).includes(needle)) continue;
    if (!groups.has(project)) groups.set(project, []);
    groups.get(project)!.push(doc);
  }
  return [...groups].sort(([a],[b]) => !a ? 1 : !b ? -1 : a.localeCompare(b,'zh-Hant'));
}
