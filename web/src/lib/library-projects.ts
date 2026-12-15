interface LibraryItem {
  title: string;
  project?: string;
  folder_paths?: string[][];
  my_review?: {version:number;reviewed_at?:number};
  published_version?: number;
  index_status?: string;
  editable?: boolean;
  metadata?: {
    source_path?: string;
    city?: string;
    drive_locations?: {source_path:string}[];
  };
}

export interface LibraryFolder<T> {
  key: string;
  name: string;
  children: Map<string,LibraryFolder<T>>;
  items: T[];
  count: number;
}

function sourceFolders(doc:LibraryItem, other:string):string[][] {
  if (doc.folder_paths?.length) return doc.folder_paths;
  // Fall back only for responses from pre-migration servers.
  const metadata = doc.metadata;
  const locations = Array.isArray(metadata?.drive_locations) ? metadata.drive_locations : [];
  const paths = [metadata?.source_path,...locations.map(location=>location.source_path)];
  const folders = paths.filter((path):path is string=>typeof path === 'string')
    .map(path=>path.split('/').slice(0,-1)
      .map(part=>part.trim().replace(/[（(][^()（）]*老師[）)]$/,'').trim())
      .filter(part=>part && !/^[^/]{1,12}老師$/.test(part)))
    .filter(parts=>parts.length);
  if (folders.length) return folders;
  // Never infer a Drive folder from the project or the file name.
  const city = typeof metadata?.city === 'string' && metadata.city.trim().replace(/^臺/,'台');
  return city && /^(台北|新北|桃園|台中|台南|高雄)市$/.test(city) ? [[city,other]] : [[other]];
}

export function reviewable(doc:LibraryItem) {
  return doc?.editable && doc.published_version > 0 &&
    (doc.index_status==='indexed' || doc.index_status==='indexed_cleanup_pending');
}

export function libraryTree<T extends LibraryItem>(
  docs:T[], query:string, review:'all'|'reviewed'|'pending', unassigned:string, other:string
) {
  const normalize = (s:string) => s.toLowerCase().replace(/台/g,'臺');
  const needle = normalize(query.trim());
  const roots = new Map<string,LibraryFolder<T>>();
  const keys:string[] = [];
  let count = 0;
  for (const doc of docs) {
    if (review !== 'all') {
      if (!reviewable(doc)) continue;
      const marked = doc.my_review?.version === doc.published_version;
      if ((review === 'reviewed') !== marked) continue;
    }
    const included = new Set<string>();
    const leaves = new Set<string>();
    for (const path of sourceFolders(doc,other)) {
      if (![doc.title,doc.project || unassigned,path.join('/')].some(s=>normalize(s).includes(needle))) continue;
      let children = roots;
      let folder:LibraryFolder<T> | undefined;
      let key = '';
      for (const name of path) {
        key += '/' + name;
        folder = children.get(name);
        if (!folder) {
          folder = {key,name,children:new Map(),items:[],count:0};
          children.set(name,folder);
          keys.push(key);
        }
        // A single original may be linked from multiple Drive locations.
        if (!included.has(key)) folder.count++;
        included.add(key);
        children = folder.children;
      }
      if (folder && !leaves.has(key)) folder.items.push(doc);
      leaves.add(key);
    }
    if (included.size) count++;
  }
  return {roots,keys,count};
}
