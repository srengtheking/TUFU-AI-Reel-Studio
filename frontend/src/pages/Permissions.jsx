import { PermissionSwitches } from "../components/ProjectPermissions.jsx";
import { Card, EmptyState, Loaded, PageHead } from "../components/kit.jsx";
import { useI18n } from "../i18n.jsx";
import { useLive } from "../lib/live.js";
import { ALL_PERMISSIONS } from "../lib/permissions.js";

/** All film projects with what the owner allowed. Voice copying and publishing are shown as separate decisions. */
export default function Permissions() {
  const { t } = useI18n();
  const live = useLive(ALL_PERMISSIONS, 20000);
  return (
    <>
      <PageHead title={t("perm_title")} text={t("perm_intro")} />
      <div className="stack">
        <Loaded live={live} isEmpty={(d) => !d.length} empty={<EmptyState title={t("perm_none")} text={t("perm_none_help")} />}>
          {(rows) => (
            <div className="stack">
              {rows.map((x) => (
                <Card key={x.id} title={x.title}>
                  <PermissionSwitches project={x.id} items={x.items} />
                </Card>
              ))}
            </div>
          )}
        </Loaded>
        <Card title={t("perm_separate")}>
          <ul>
            <li>{t("perm_sep_voice")} <a href="#/voices">{t("n_voices")}</a></li>
            <li>{t("perm_sep_publish")} <a href="#/assistant/rights">{t("nav_rights")}</a> · <a href="#/telegram">{t("nav_telegram")}</a></li>
          </ul>
        </Card>
      </div>
    </>
  );
}
