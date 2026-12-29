import test from "node:test";
import assert from "node:assert/strict";
import {
  LOCALE_LABELS,
  SUPPORTED_UI_LOCALES,
  UI_TRANSLATIONS,
  getUiDictionary,
  resolveUiLocale,
} from "./i18n.ts";

test("resolveUiLocale normalizes supported locale variants", () => {
  assert.equal(resolveUiLocale("en-US"), "en");
  assert.equal(resolveUiLocale("pt_br"), "pt-BR");
  assert.equal(resolveUiLocale("pt-PT"), "pt-BR");
  assert.equal(resolveUiLocale("es-MX"), "es");
  assert.equal(resolveUiLocale("fr-CA"), "fr");
  assert.equal(resolveUiLocale("de-DE"), "de");
  assert.equal(resolveUiLocale("tr-TR"), "tr");
  assert.equal(resolveUiLocale("ja-JP"), "ja");
  assert.equal(resolveUiLocale("ru-RU"), "ru");
  assert.equal(resolveUiLocale("ko-KR", "en"), "en");
  assert.equal(resolveUiLocale("", "fr"), "fr");
});

test("every supported locale provides complete non-empty UI translations", () => {
  for (const locale of SUPPORTED_UI_LOCALES) {
    assert.ok(LOCALE_LABELS[locale].length > 0);
    const dict = UI_TRANSLATIONS[locale];
    assert.ok(dict.tabs.player.length > 0);
    assert.ok(dict.tabs.filters.length > 0);
    assert.ok(dict.tabs.stats.length > 0);
    assert.ok(dict.tabs.overview.length > 0);
    assert.ok(dict.tabs.commands.length > 0);
    assert.ok(dict.tabs.deploy.length > 0);
    assert.ok(dict.activity.tabs.queue.length > 0);
    assert.ok(dict.activity.tabs.lyrics.length > 0);
    assert.ok(dict.activity.tabs.trivia.length > 0);
    assert.ok(dict.activity.tabs.room.length > 0);
    assert.ok(dict.activity.smartShuffle.length > 0);
    assert.ok(dict.activity.shuffleQueue.length > 0);
    assert.ok(dict.activity.reverseQueue.length > 0);
    assert.ok(dict.activity.dedupeQueue.length > 0);
    assert.ok(dict.activity.clearQueue.length > 0);
    assert.ok(dict.activity.confirmClear.length > 0);
    assert.ok(dict.activity.filterQueuePlaceholder.length > 0);
    assert.ok(dict.activity.libraryTitle.length > 0);
    assert.ok(dict.activity.voiceTarget.length > 0);
    assert.ok(dict.activity.volumeLabel.length > 0);
    assert.ok(dict.activity.startTrivia.length > 0);
    assert.ok(dict.activity.roundsLabel.length > 0);
    assert.ok(dict.activity.listenBrowser.length > 0);
    assert.deepEqual(getUiDictionary(locale), dict);
  }
});
