/** 技能里的一个文件,审阅和详情共用同一个形状。 */
export interface SkillContentFile {
  path: string;
  size: number;
  script?: boolean;
  text?: string | null;
  binary?: boolean;
}

export interface FolderNode {
  name: string;
  path: string;
  folders: FolderNode[];
  files: SkillContentFile[];
  size: number;
  count: number;
}

export function buildFileTree(files: readonly SkillContentFile[]): FolderNode {
  const root: FolderNode = { name: "", path: "", folders: [], files: [], size: 0, count: 0 };
  const byPath = new Map<string, FolderNode>([["", root]]);
  for (const file of files) {
    const parts = file.path.split("/");
    if (parts.length === 1) {
      root.files.push(file);
      continue;
    }
    let parent = root;
    let prefix = "";
    for (const part of parts.slice(0, -1)) {
      prefix = prefix ? `${prefix}/${part}` : part;
      let folder = byPath.get(prefix);
      if (!folder) {
        folder = { name: part, path: prefix, folders: [], files: [], size: 0, count: 0 };
        byPath.set(prefix, folder);
        parent.folders.push(folder);
      }
      folder.size += file.size;
      folder.count += 1;
      parent = folder;
    }
    parent.files.push(file);
  }
  return root;
}

export function allFolderPaths(node: FolderNode): string[] {
  return node.folders.flatMap((folder) => [folder.path, ...allFolderPaths(folder)]);
}
