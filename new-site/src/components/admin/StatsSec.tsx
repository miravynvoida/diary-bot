import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import { ApiError } from '../../api/client';
import * as owner from '../../api/owner';
import type { Platform } from '../../api/owner';
import { SiteCheckbox } from '../common/SiteCheckbox';

const PLATFORM_LABEL: Record<Platform, string> = { telegram: 'Telegram', max: 'MAX', web: 'Сайт' };
const PLATFORM_COLOR: Record<Platform, string> = { telegram: '#4DA3FF', max: '#7B8CFF', web: '#34D399' };
const SOURCE_LABEL: Record<string, string> = { bot: 'Бот', miniapp: 'Mini App', site: 'Сайт' };
const DEVICE_LABEL: Record<string, string> = { mobile: 'Телефон', desktop: 'Компьютер', tablet: 'Планшет', unknown: 'Не определено' };
const PERIODS = [7, 30, 90];

const errMessage = (e: unknown) => (e instanceof ApiError ? e.message : 'Что-то пошло не так');

const fmtDateTime = (iso: string | null): string => {
  if (!iso) return '—';
  const d = new Date(iso);
  return d.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
};

const fmtDay = (iso: string): string => iso.slice(8, 10) + '.' + iso.slice(5, 7);

const Trend: React.FC<{ pct: number | null }> = ({ pct }) => {
  if (pct === null) return <span className="text-ink-6">нет данных за прошлый период</span>;
  const up = pct >= 0;
  return (
    <span className={up ? 'text-emerald-300' : 'text-rose-300'}>
      {up ? '▲' : '▼'} {Math.abs(pct)}% к прошлому периоду
    </span>
  );
};

const Card: React.FC<{ label: string; value: React.ReactNode; hint?: string }> = ({ label, value, hint }) => (
  <div className="surface rounded-2xl p-3.5">
    <div className="text-[11px] text-ink-6">{label}</div>
    <div className="text-xl font-semibold tabular-nums mt-0.5">{value}</div>
    {hint && <div className="text-[11px] text-ink-6 mt-0.5">{hint}</div>}
  </div>
);

const Block: React.FC<{ title: string; hint?: string; children: React.ReactNode }> = ({ title, hint, children }) => (
  <section className="space-y-2">
    <div className="px-1">
      <h3 className="text-sm font-semibold">{title}</h3>
      {hint && <p className="text-[11px] text-ink-6 leading-relaxed">{hint}</p>}
    </div>
    <div className="surface rounded-2xl p-3.5">{children}</div>
  </section>
);

const Bar: React.FC<{ pct: number; color: string }> = ({ pct, color }) => (
  <div className="h-1.5 rounded-full bg-ov/[0.06] overflow-hidden">
    <div className="h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, pct))}%`, background: color }} />
  </div>
);

export const StatsSec: React.FC = () => {
  const { showToast } = useJournal();

  const [days, setDays] = useState(30);
  const [overview, setOverview] = useState<owner.OverviewStats | null>(null);
  const [groups, setGroups] = useState<owner.GroupsStats | null>(null);
  const [loading, setLoading] = useState(true);

  const [feed, setFeed] = useState<owner.LoginEvent[]>([]);
  const [feedPlatform, setFeedPlatform] = useState<Platform | ''>('');
  const [feedAll, setFeedAll] = useState(false);
  const [feedMore, setFeedMore] = useState(false);

  const [users, setUsers] = useState<owner.UserActivity[]>([]);
  const [usersTotal, setUsersTotal] = useState(0);
  const [usersGroup, setUsersGroup] = useState('');
  const [inactiveOnly, setInactiveOnly] = useState(false);

  const FEED_PAGE = 30;

  const loadMain = useCallback(async () => {
    setLoading(true);
    try {
      const [o, g] = await Promise.all([owner.fetchOverview(days), owner.fetchGroupsStats(days)]);
      setOverview(o);
      setGroups(g);
    } catch (e) {
      showToast(errMessage(e), 'error');
    } finally {
      setLoading(false);
    }
  }, [days, showToast]);

  const loadFeed = useCallback(
    async (append: boolean, offset: number) => {
      try {
        const r = await owner.fetchLogins({
          platform: feedPlatform || undefined,
          limit: FEED_PAGE,
          offset,
          onlyEntries: !feedAll,
        });
        setFeed((prev) => (append ? [...prev, ...r.items] : r.items));
        setFeedMore(r.items.length === FEED_PAGE);
      } catch (e) {
        showToast(errMessage(e), 'error');
      }
    },
    [feedPlatform, feedAll, showToast],
  );

  const loadUsers = useCallback(async () => {
    try {
      const r = await owner.fetchUsersActivity({ days, group: usersGroup || undefined, inactiveOnly });
      setUsers(r.items);
      setUsersTotal(r.total);
    } catch (e) {
      showToast(errMessage(e), 'error');
    }
  }, [days, usersGroup, inactiveOnly, showToast]);

  useEffect(() => void loadMain(), [loadMain]);
  useEffect(() => void loadFeed(false, 0), [loadFeed]);
  useEffect(() => void loadUsers(), [loadUsers]);

  const allGroups = useMemo(() => (groups ? groups.streams.flatMap((s) => s.groups.map((g) => g.group)) : []), [groups]);
  const maxDaily = useMemo(() => Math.max(1, ...(overview?.daily.map((d) => d.users) ?? [1])), [overview]);
  const maxHour = useMemo(() => Math.max(1, ...(overview?.hours_msk ?? [1])), [overview]);

  if (loading && !overview) return <div className="text-xs text-ink-5 p-4">Загружаем статистику…</div>;
  if (!overview || !groups) return <div className="text-xs text-ink-5 p-4">Нет данных</div>;

  const t = overview.totals;

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <p className="text-[11px] text-ink-6 max-w-md leading-relaxed">
          «Вход» — начало сессии: открытие Mini App/сайта или первое действие в боте после 30 минут тишины. Один человек,
          зашедший с трёх платформ, считается в каждой, но один раз в «активных».
        </p>
        <div className="flex gap-1">
          {PERIODS.map((p) => (
            <button
              key={p}
              onClick={() => setDays(p)}
              className={`px-3 py-1.5 rounded-lg text-xs cursor-pointer ${
                days === p ? 'bg-ov/[0.12] text-ink font-semibold' : 'text-ink-4 hover:bg-ov/[0.05]'
              }`}
            >
              {p} дн.
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
        <Card label="Активных за период" value={`${t.active_users} / ${t.users}`} hint={`не заходили: ${t.inactive_users}`} />
        <Card label="DAU / WAU / MAU" value={`${t.dau} / ${t.wau} / ${t.mau}`} hint="за сутки / неделю / месяц" />
        <Card
          label="Привязано"
          value={`TG ${t.linked.telegram} · MAX ${t.linked.max}`}
          hint={`открытых сессий сайта: ${t.linked.web_sessions_users} чел.`}
        />
        <Card label="Входов за период" value={overview.platforms.reduce((a, p) => a + p.entries, 0)} />
      </div>

      <Block
        title="Платформы: что стоит содержать"
        hint="Люди = уникальные пользователи. «Только здесь» — те, кто пользуется только этой платформой: если их мало, платформу можно отключить без потерь."
      >
        <div className="space-y-4">
          {overview.platforms.map((p) => (
            <div key={p.platform} className="space-y-1.5">
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-sm font-medium" style={{ color: PLATFORM_COLOR[p.platform] }}>
                  {PLATFORM_LABEL[p.platform]}
                </span>
                <span className="text-xs tabular-nums text-ink-3">
                  {p.users} чел. · {p.entries} входов · {p.share_pct}% активных
                </span>
              </div>
              <Bar pct={p.share_pct} color={PLATFORM_COLOR[p.platform]} />
              <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-[11px] text-ink-4">
                <span>только здесь: {p.exclusive_users}</span>
                <span>действий: {p.events}</span>
                <Trend pct={p.trend_pct} />
              </div>
            </div>
          ))}
        </div>
      </Block>

      <div className="grid md:grid-cols-3 gap-4">
        <Block title="Точки входа">
          <div className="space-y-1.5 text-xs">
            {overview.by_source.length === 0 && <div className="text-ink-6">Пока пусто</div>}
            {overview.by_source.map((s) => (
              <div key={`${s.platform}-${s.source}`} className="flex justify-between gap-2">
                <span style={{ color: PLATFORM_COLOR[s.platform] }}>
                  {PLATFORM_LABEL[s.platform]} · {SOURCE_LABEL[s.source] ?? s.source}
                </span>
                <span className="tabular-nums text-ink-3">
                  {s.users} чел. / {s.entries}
                </span>
              </div>
            ))}
          </div>
        </Block>
        <Block title="Устройства">
          <div className="space-y-1.5 text-xs">
            {overview.devices.map((d) => (
              <div key={d.device} className="flex justify-between gap-2">
                <span>{DEVICE_LABEL[d.device] ?? d.device}</span>
                <span className="tabular-nums text-ink-3">
                  {d.users} чел. / {d.entries}
                </span>
              </div>
            ))}
          </div>
        </Block>
        <Block title="Системы">
          <div className="space-y-1.5 text-xs">
            {overview.os.map((o) => (
              <div key={o.os} className="flex justify-between gap-2">
                <span>{o.os}</span>
                <span className="tabular-nums text-ink-3">
                  {o.users} чел. / {o.entries}
                </span>
              </div>
            ))}
          </div>
        </Block>
      </div>

      <Block title="Активность по дням" hint="Уникальные люди в день. Цвета — платформы (один человек может быть в нескольких).">
        <div className="flex items-end gap-[3px] h-32 overflow-x-auto">
          {overview.daily.map((d) => (
            <div key={d.date} className="flex-1 min-w-[6px] flex flex-col justify-end h-full group relative">
              <div className="flex flex-col-reverse rounded-sm overflow-hidden" style={{ height: `${(d.users / maxDaily) * 100}%` }}>
                {(['telegram', 'max', 'web'] as Platform[]).map((p) =>
                  d[p] ? <div key={p} style={{ flex: d[p], background: PLATFORM_COLOR[p] }} /> : null,
                )}
              </div>
              <div className="hidden group-hover:block absolute bottom-full left-1/2 -translate-x-1/2 mb-1 px-2 py-1 rounded-md surface-elevated text-[10px] whitespace-nowrap z-10">
                {fmtDay(d.date)}: {d.users} чел., {d.entries} входов
              </div>
            </div>
          ))}
        </div>
        <div className="flex justify-between text-[10px] text-ink-6 mt-1">
          <span>{overview.daily[0] ? fmtDay(overview.daily[0].date) : ''}</span>
          <span>{overview.daily.length ? fmtDay(overview.daily[overview.daily.length - 1].date) : ''}</span>
        </div>
      </Block>

      <Block title="Время суток (МСК)" hint="Когда приходят входы — подскажет, в какое время ставить рассылки.">
        <div className="flex items-end gap-[3px] h-20">
          {overview.hours_msk.map((v, h) => (
            <div key={h} className="flex-1 flex flex-col justify-end h-full" title={`${h}:00 — ${v}`}>
              <div className="rounded-sm bg-ink-4" style={{ height: `${(v / maxHour) * 100}%`, minHeight: v ? 2 : 0 }} />
            </div>
          ))}
        </div>
        <div className="flex justify-between text-[10px] text-ink-6 mt-1">
          <span>0:00</span>
          <span>12:00</span>
          <span>23:00</span>
        </div>
      </Block>

      <Block
        title="Самые активные потоки и группы"
        hint="Отсортировано по числу действий. «Охват» — доля студентов, которые заходили хоть раз."
      >
        <div className="space-y-4">
          {groups.streams.map((st) => (
            <div key={st.stream_id} className="space-y-1.5">
              <div className="flex justify-between gap-2 text-xs">
                <span className="font-semibold">{st.name}</span>
                <span className="tabular-nums text-ink-3">
                  {st.events} действий · охват {st.activity_rate_pct}% ({st.active_users}/{st.students})
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-[11px]">
                  <thead className="text-ink-6 text-left">
                    <tr>
                      <th className="py-1 pr-2 font-medium">Группа</th>
                      <th className="py-1 pr-2 font-medium">Охват</th>
                      <th className="py-1 pr-2 font-medium">Действий</th>
                      <th className="py-1 pr-2 font-medium">На студента</th>
                      <th className="py-1 pr-2 font-medium">В боте</th>
                      <th className="py-1 pr-2 font-medium">TG / MAX привязано</th>
                      <th className="py-1 font-medium">Был(а) последний раз</th>
                    </tr>
                  </thead>
                  <tbody>
                    {st.groups.map((g) => (
                      <tr key={g.group} className="border-t border-ov/[0.05]">
                        <td className="py-1.5 pr-2 font-medium text-ink">{g.group}</td>
                        <td className="py-1.5 pr-2 tabular-nums">
                          {g.activity_rate_pct}% ({g.active_users}/{g.students})
                        </td>
                        <td className="py-1.5 pr-2 tabular-nums">{g.events}</td>
                        <td className="py-1.5 pr-2 tabular-nums">{g.events_per_student}</td>
                        <td className="py-1.5 pr-2 tabular-nums">{g.bot_events}</td>
                        <td className="py-1.5 pr-2 tabular-nums">
                          {g.linked_telegram} / {g.linked_max}
                        </td>
                        <td className="py-1.5 tabular-nums">{fmtDateTime(g.last_activity)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
          {groups.staff_events > 0 && (
            <div className="text-[11px] text-ink-6">Админы и преподаватели (вне групп): {groups.staff_events} действий</div>
          )}
        </div>
      </Block>

      <Block title="Лента входов" hint="Кто, когда, через что и с какого устройства.">
        <div className="flex flex-wrap gap-2 mb-3">
          <select
            value={feedPlatform}
            onChange={(e) => setFeedPlatform(e.target.value as Platform | '')}
            className="surface-elevated rounded-lg px-2 py-1.5 text-xs"
          >
            <option value="">Все платформы</option>
            {(Object.keys(PLATFORM_LABEL) as Platform[]).map((p) => (
              <option key={p} value={p}>
                {PLATFORM_LABEL[p]}
              </option>
            ))}
          </select>
          <label className="flex items-center gap-1.5 text-xs text-ink-4 cursor-pointer">
            <SiteCheckbox checked={feedAll} onChange={setFeedAll} aria-label="Каждое действие" />
            показывать каждое действие
          </label>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-[11px]">
            <thead className="text-ink-6 text-left">
              <tr>
                <th className="py-1 pr-2 font-medium">Когда (МСК)</th>
                <th className="py-1 pr-2 font-medium">Кто</th>
                <th className="py-1 pr-2 font-medium">Группа</th>
                <th className="py-1 pr-2 font-medium">Через</th>
                <th className="py-1 font-medium">Устройство</th>
              </tr>
            </thead>
            <tbody>
              {feed.map((e) => (
                <tr key={e.id} className="border-t border-ov/[0.05]">
                  <td className="py-1.5 pr-2 tabular-nums whitespace-nowrap">{fmtDateTime(e.at)}</td>
                  <td className="py-1.5 pr-2 text-ink">{e.user}</td>
                  <td className="py-1.5 pr-2">{e.group}</td>
                  <td className="py-1.5 pr-2 whitespace-nowrap" style={{ color: PLATFORM_COLOR[e.platform] }}>
                    {PLATFORM_LABEL[e.platform]} · {SOURCE_LABEL[e.source] ?? e.source}
                    {e.kind === 'login' ? ' (вход)' : ''}
                  </td>
                  <td className="py-1.5 whitespace-nowrap">
                    {DEVICE_LABEL[e.device] ?? e.device}
                    {e.os && e.os !== '—' ? `, ${e.os}` : ''}
                    {e.browser && e.browser !== '—' ? `, ${e.browser}` : ''}
                  </td>
                </tr>
              ))}
              {feed.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-3 text-center text-ink-6">
                    Пока нет входов
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {feedMore && (
          <button
            onClick={() => void loadFeed(true, feed.length)}
            className="mt-3 w-full py-2 rounded-xl surface-elevated text-xs cursor-pointer"
          >
            Показать ещё
          </button>
        )}
      </Block>

      <Block title="Люди" hint="Последняя активность и платформы каждого. Фильтр «не заходили» — кого пора звать.">
        <div className="flex flex-wrap gap-2 mb-3">
          <select
            value={usersGroup}
            onChange={(e) => setUsersGroup(e.target.value)}
            className="surface-elevated rounded-lg px-2 py-1.5 text-xs"
          >
            <option value="">Все группы</option>
            {allGroups.map((g) => (
              <option key={g} value={g}>
                {g}
              </option>
            ))}
          </select>
          <label className="flex items-center gap-1.5 text-xs text-ink-4 cursor-pointer">
            <SiteCheckbox
              checked={inactiveOnly}
              onChange={setInactiveOnly}
              aria-label="Только неактивные"
            />
            только не заходившие за {days} дн.
          </label>
          <span className="text-[11px] text-ink-6 self-center">всего: {usersTotal}</span>
        </div>
        <div className="overflow-x-auto max-h-96 overflow-y-auto">
          <table className="w-full text-[11px]">
            <thead className="text-ink-6 text-left sticky top-0 bg-surface">
              <tr>
                <th className="py-1 pr-2 font-medium">Студент</th>
                <th className="py-1 pr-2 font-medium">Группа</th>
                <th className="py-1 pr-2 font-medium">Последний раз</th>
                <th className="py-1 pr-2 font-medium">Входов</th>
                <th className="py-1 font-medium">Платформы</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="border-t border-ov/[0.05]">
                  <td className="py-1.5 pr-2 text-ink">{u.full_name}</td>
                  <td className="py-1.5 pr-2">{u.group}</td>
                  <td className="py-1.5 pr-2 tabular-nums whitespace-nowrap">{fmtDateTime(u.last_activity)}</td>
                  <td className="py-1.5 pr-2 tabular-nums">{u.entries}</td>
                  <td className="py-1.5">
                    {u.platforms.length
                      ? u.platforms.map((p) => PLATFORM_LABEL[p]).join(', ')
                      : u.has_telegram
                        ? '—'
                        : 'не привязан'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Block>
    </div>
  );
};
