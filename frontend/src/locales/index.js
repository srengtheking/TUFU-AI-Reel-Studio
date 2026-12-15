// One JSON file per feature and language. A key lives in exactly one file; tests/locales.test.mjs checks that English and
// Khmer have the same keys and the same {placeholders}.
import enAssistant from "./en/assistant.json";
import enCore from "./en/core.json";
import enDirector from "./en/director.json";
import enHardware from "./en/hardware.json";
import enMaster from "./en/master.json";
import enMovie from "./en/movie.json";
import enRealvideo from "./en/realvideo.json";
import enSound from "./en/sound.json";
import enStudio from "./en/studio.json";
import enWords from "./en/words.json";
import enTelegram from "./en/telegram.json";
import enVoiceclean from "./en/voiceclean.json";
import kmAssistant from "./km/assistant.json";
import kmCore from "./km/core.json";
import kmDirector from "./km/director.json";
import kmHardware from "./km/hardware.json";
import kmMaster from "./km/master.json";
import kmMovie from "./km/movie.json";
import kmRealvideo from "./km/realvideo.json";
import kmSound from "./km/sound.json";
import kmStudio from "./km/studio.json";
import kmWords from "./km/words.json";
import kmTelegram from "./km/telegram.json";
import kmVoiceclean from "./km/voiceclean.json";

export const DICTIONARIES = {
  en: {
    ...enCore,
    ...enAssistant,
    ...enMaster,
    ...enMovie,
    ...enHardware,
    ...enTelegram,
    ...enRealvideo,
    ...enDirector,
    ...enVoiceclean,
    ...enSound,
    ...enStudio,
    ...enWords,
  },
  km: {
    ...kmCore,
    ...kmAssistant,
    ...kmMaster,
    ...kmMovie,
    ...kmHardware,
    ...kmTelegram,
    ...kmRealvideo,
    ...kmDirector,
    ...kmVoiceclean,
    ...kmSound,
    ...kmStudio,
    ...kmWords,
  },
};

/** Look up a key and fill its {placeholders}. Unknown keys come back unchanged so a missing label is visible. */
export function translate(lang, key, vars) {
  const s = DICTIONARIES[lang]?.[key] ?? DICTIONARIES.en[key] ?? key;
  return vars ? s.replace(/\{(\w+)\}/g, (m, k) => vars[k] ?? m) : s;
}

/** Label of a plain value such as "low angle" or "2d_animation" (words.json); values without one come back unchanged. */
export const word = (lang, value) => DICTIONARIES[lang]?.[`word_${String(value ?? "").toLowerCase().replace(/[^a-z0-9]+/g, "_")}`] ?? value;
