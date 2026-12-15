import { createContext, useContext, useMemo, useState } from "react";
import { loadLocal, saveLocal, setErrorLabels } from "./api.js";
import { translate, word } from "./locales/index.js";

const I18nContext = createContext({ t: (k) => k, w: (v) => v, lang: "en", setLang: () => {} });

export function I18nProvider({ children }) {
  const [lang, setLangState] = useState(() => (loadLocal("tufu.uiLang", "en") === "km" ? "km" : "en"));
  const value = useMemo(
    () => ({
      lang,
      setLang: (l) => {
        setLangState(l);
        saveLocal("tufu.uiLang", l);
      },
      t: (key, vars) => translate(lang, key, vars),
      // A value from the server or a plain option ("low angle"): its label when there is one, else the value itself
      w: (value) => word(lang, value),
    }),
    [lang],
  );
  setErrorLabels((key) => translate(lang, key));
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export const useI18n = () => useContext(I18nContext);
