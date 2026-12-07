import { describe, expect, it } from "vitest";

import { readStockCredits, stockCreditsText } from "@/components/jobs/stockCredits";

describe("stock credits file", () => {
  it("keeps one block per item with its source page and licence link", () => {
    const credits = readStockCredits({
      credits: [
        { title: "Sea", creator: "Ann", license: "CC BY 4.0", page_url: "https://p/1", license_url: "https://l/by", provider: "openverse" },
        { asset_name: "clip.mp4", provider: "pexels", page_url: "https://p/2" },
        null,
        { title: "" },
      ],
    });
    expect(stockCreditsText(credits, "Media credits")).toBe(
      "Media credits\n\nSea · Ann · CC BY 4.0\nhttps://p/1\nhttps://l/by\n\nclip.mp4\nhttps://p/2\n",
    );
  });

  it("reads nothing out of a result without credits", () => {
    expect(readStockCredits({ asset_id: "a" })).toEqual([]);
    expect(readStockCredits(null)).toEqual([]);
  });
});
