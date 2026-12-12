import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import type { Sequence } from "@/api/domains/editor";

import { sequenceCellKey, sequenceListKey, writeSequence } from "./sequenceCache";

const sequence = (revision: number, id = "s-1", projectId = "p-1") =>
  ({ id, project_id: projectId, revision }) as Sequence;

describe("writeSequence", () => {
  it("更新剪辑页的工程列表和画板格", () => {
    const qc = new QueryClient();
    const before = sequence(1);
    const after = sequence(2);
    qc.setQueryData(sequenceListKey("p-1"), [before]);
    qc.setQueryData(sequenceCellKey("s-1"), before);

    writeSequence(qc, after);

    expect(qc.getQueryData(sequenceListKey("p-1"))).toEqual([after]);
    expect(qc.getQueryData(sequenceCellKey("s-1"))).toEqual(after);
  });

  it("不凭空创建没在缓存里的读取面", () => {
    const qc = new QueryClient();
    qc.setQueryData(sequenceListKey("p-1"), []);

    writeSequence(qc, sequence(2));

    expect(qc.getQueryData(sequenceCellKey("s-1"))).toBeUndefined();
  });
});
