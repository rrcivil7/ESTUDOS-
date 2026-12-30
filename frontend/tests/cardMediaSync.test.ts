import assert from "node:assert/strict";
import test from "node:test";
import { syncMissingMediaFromAnki } from "../src/lib/ankiLocal.ts";
import { sanitizeCardHtml } from "../src/lib/ankiReview.ts";
import { findCardImages, removeCardImage } from "../src/lib/cardMedia.ts";

test("sanitizeCardHtml normaliza atributos com aspas duplicadas de CSV em tags <img>", () => {
  const dirty = '<div class="x"><img src=""paste-6b494c85.jpg"" style=""max-width:100%;""></div>';
  const clean = sanitizeCardHtml(dirty);
  assert.equal(clean, '<div class="x"><img src="paste-6b494c85.jpg" style="max-width:100%;"></div>');
});

test("findCardImages e removeCardImage removem imagens com entidades &amp;, tags maiusculas, wrappers e indices especificos", () => {
  const htmlWithEntities =
    '<p>Texto</p><div class="card-media"><img src="https://cdn.example.com/exame.png?w=400&amp;h=300" alt="A > B" loading="lazy" /></div>';
  const imgs = findCardImages(htmlWithEntities);
  assert.equal(imgs.length, 1);
  assert.equal(imgs[0].src, "https://cdn.example.com/exame.png?w=400&h=300");

  const removed = removeCardImage(htmlWithEntities, imgs[0]);
  assert.equal(removed, "<p>Texto</p>");

  const multiHtml =
    '<p>Antes</p><IMG SRC="https://cdn.example.com/1.jpg"><div class="card-media" style="margin:4px"><img src="https://cdn.example.com/2.jpg"></div>';
  const multiImgs = findCardImages(multiHtml);
  assert.equal(multiImgs.length, 2);

  const withoutSecond = removeCardImage(multiHtml, multiImgs[1]);
  assert.equal(withoutSecond, '<p>Antes</p><IMG SRC="https://cdn.example.com/1.jpg">');

  const withoutFirst = removeCardImage(multiHtml, multiImgs[0]);
  assert.equal(
    withoutFirst,
    '<p>Antes</p><div class="card-media" style="margin:4px"><img src="https://cdn.example.com/2.jpg"></div>'
  );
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
