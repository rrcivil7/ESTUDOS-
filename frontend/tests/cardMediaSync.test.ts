import assert from "node:assert/strict";
import test from "node:test";
import { syncMissingMediaFromAnki } from "../src/lib/ankiLocal.ts";
import { sanitizeCardHtml } from "../src/lib/ankiReview.ts";

test("sanitizeCardHtml normaliza atributos com aspas duplicadas de CSV em tags <img>", () => {
  const dirty = '<div class="x"><img src=""paste-6b494c85.jpg"" style=""max-width:100%;""></div>';
  const clean = sanitizeCardHtml(dirty);
  assert.equal(clean, '<div class="x"><img src="paste-6b494c85.jpg" style="max-width:100%;"></div>');
});

test("syncMissingMediaFromAnki baixa imagens locais do AnkiConnect em lotes e trata URL-encoded", async () => {
  const retrieved: string[] = [];
  const uploadedBatches: Array<Array<{ filename: string; base64: string }>> = [];

  const res = await syncMissingMediaFromAnki(
    "http://127.0.0.1:8765",
    async () => ({
      missing_files: ["paste-1.jpg", "foto%20exame.png", "inexistente.png"],
      count: 3,
      cards_agenda: 2,
      cards_acervo: 3,
      repaired_from_cache: 1,
    }),
    async (files) => {
      uploadedBatches.push(files);
      return { uploaded: files.length, cards_agenda: 1, cards_acervo: files.length };
    },
    {
      batchSize: 2,
      call: async <T>(_url: string, action: string, params?: Record<string, unknown>): Promise<T> => {
        assert.equal(action, "retrieveMediaFile");
        const fn = String(params?.filename || "");
        retrieved.push(fn);
        if (fn === "paste-1.jpg") return "QUJD" as unknown as T;
        if (fn === "foto exame.png") return "REVG" as unknown as T;
        return false as unknown as T;
      },
    }
  );

  assert.equal(res.totalMissing, 3);
  assert.equal(res.repairedFromCache, 1);
  assert.equal(res.uploaded, 2);
  assert.equal(res.failed, 1);
  assert.deepEqual(retrieved, ["paste-1.jpg", "foto%20exame.png", "foto exame.png", "inexistente.png"]);
  assert.equal(uploadedBatches.length, 1);
  assert.equal(uploadedBatches[0].length, 2);
});
