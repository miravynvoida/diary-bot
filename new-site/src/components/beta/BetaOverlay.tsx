import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { FlaskConical, X, RefreshCw, Trash2, Copy } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';
import { betaApi, type BetaClockCommand, type BetaPerson, type BetaState } from '../../api/beta';
import { clearBetaLog, getBetaLog, subscribeBetaLog } from '../../utils/betaLog';
import { getBetaHudOn, setBetaHudOn, subscribeBetaHud } from '../../utils/betaHud';
import { SiteDateField } from '../common/SiteDateField';
import { SiteTimePicker } from '../common/SiteTimePicker';
import { formatDateTimeRu } from '../../utils/calendar';

type Tab = 'state' | 'clock' | 'actions' | 'data' | 'as' | 'log';
const TABS: { id: Tab; label: string }[] = [
  { id: 'state', label: 'Состояние' },
  { id: 'clock', label: 'Часы' },
  { id: 'actions', label: 'Действия' },
  { id: 'data', label: 'Данные' },
  { id: 'as', label: 'Войти как' },
  { id: 'log', label: 'Лог' },
];

const btn =
  'px-3 py-2 rounded-xl surface-elevated text-[12px] font-medium text-ink-3 hover:text-ink active:scale-[0.97] transition cursor-pointer disabled:opacity-40 disabled:cursor-default';
const btnDanger = `${btn} !text-danger`;

function errText(e: unknown): string {
  return e instanceof Error ? e.message : 'Ошибка';
}

/**
 * Бета-панель для ТЕСТОВОГО бота (BETA_TEST=on на сервере; тестировщик — админ/создатель/BETA_TESTERS).
 * Сдвиг часов влияет на сервер целиком (рассылки, опрос, архив ДЗ) — в проде режим должен быть выключен.
 */
export const BetaOverlay: React.FC = () => {
  const { isBetaTester, asUser, activeGroup, refreshAll, showToast } = useJournal();
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Tab>('state');
  const [st, setSt] = useState<BetaState | null>(null);
  const [people, setPeople] = useState<BetaPerson[]>([]);
  const [asFilter, setAsFilter] = useState<'all' | 'student' | 'staff' | 'admin'>('all');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [setTime, setSetTime] = useState('');

  // Плавающий значок можно перетаскивать, чтобы он не закрывал интерфейс
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const drag = useRef<{ dx: number; dy: number; moved: boolean } | null>(null);

  const log = useSyncExternalStore(subscribeBetaLog, getBetaLog);
  const hudOn = useSyncExternalStore(subscribeBetaHud, getBetaHudOn, () => false);

  const load = useCallback(async () => {
    try {
      setSt(await betaApi.state(activeGroup));
    } catch (e) {
      setResult({ ok: false, text: errText(e) });
    }
  }, [activeGroup]);

  const loadPeople = useCallback(async () => {
    try {
      const r = await betaApi.people();
      setPeople(r.people);
    } catch (e) {
      setResult({ ok: false, text: errText(e) });
    }
  }, []);

  useEffect(() => {
    if (isBetaTester && open) void load();
  }, [isBetaTester, open, load]);

  useEffect(() => {
    if (isBetaTester && open && tab === 'as') void loadPeople();
  }, [isBetaTester, open, tab, loadPeople]);

  if (!isBetaTester) return null;

  const run = async (fn: () => Promise<string | void>, reload = false) => {
    setBusy(true);
    setResult(null);
    try {
      const text = await fn();
      setResult({ ok: true, text: text || 'Готово' });
      await load();
      if (reload) await refreshAll();
    } catch (e) {
      setResult({ ok: false, text: errText(e) });
    } finally {
      setBusy(false);
    }
  };

  const clock = (cmd: BetaClockCommand) =>
    run(async () => {
      const r = await betaApi.clock({ ...cmd, group: activeGroup });
      return `Время: ${formatDateTimeRu(r.clock.now_iso || r.clock.now)}`;
    }, true);

  const shifted = st?.clock.shifted;
  const onPointerDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    drag.current = { dx: e.clientX - r.left, dy: e.clientY - r.top, moved: false };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onPointerMove = (e: React.PointerEvent<HTMLButtonElement>) => {
    const d = drag.current;
    if (!d) return;
    d.moved = true;
    const x = Math.min(window.innerWidth - 56, Math.max(0, e.clientX - d.dx));
    const y = Math.min(window.innerHeight - 56, Math.max(0, e.clientY - d.dy));
    setPos({ x, y });
  };
  const onPointerUp = () => {
    const moved = drag.current?.moved;
    drag.current = null;
    if (!moved) setOpen(true);
  };

  return (
    <>
      {!open && (
        <button
          type="button"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          style={pos ? { left: pos.x, top: pos.y, touchAction: 'none' } : { right: 12, bottom: 112, touchAction: 'none' }}
          className="fixed z-[100] h-12 px-3 rounded-2xl bg-warn/90 text-on-inverse flex items-center gap-1.5 text-[11px] font-bold shadow-lg select-none cursor-grab"
          aria-label="Открыть бета-панель"
        >
          <FlaskConical size={16} />
          BETA
          {asUser ? ' 👁' : ''}
          {shifted && st ? ` ${st.clock.offset_minutes > 0 ? '+' : ''}${Math.round(st.clock.offset_minutes / 60)}ч` : ''}
        </button>
      )}

      {open && (
        <div className="fixed inset-0 z-[100] flex items-end justify-center bg-black/60" onClick={() => setOpen(false)}>
          <div
            className="w-full max-w-md max-h-[85vh] flex flex-col rounded-t-3xl bg-surface border border-ov/[0.08] text-ink"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center gap-2 px-4 pt-4 pb-2">
              <FlaskConical size={16} className="text-warn" />
              <div className="font-semibold text-[14px] flex-1 min-w-0">
                BETA-панель <span className="text-ink-5 font-normal text-[11px]">· {st?.group || activeGroup}</span>
                {st?.version_label && (
                  <div className="mt-1">
                    <span
                      className="inline-block font-mono text-[11px] font-bold px-1.5 py-0.5 rounded tracking-tight"
                      style={{
                        background: '#000',
                        color: '#fff',
                        boxShadow: '0 0 0 1px #000',
                        textShadow: '0 0 1px #000',
                      }}
                    >
                      {st.version_label}
                    </span>
                  </div>
                )}
                {asUser && (
                  <div className="text-[11px] font-normal text-warn mt-0.5">
                    Смотрите как: {asUser.name} ({asUser.role}, {asUser.group})
                  </div>
                )}
              </div>
              <button type="button" className={btn} onClick={() => void load()} aria-label="Обновить">
                <RefreshCw size={13} />
              </button>
              <button type="button" className={btn} onClick={() => setOpen(false)} aria-label="Закрыть">
                <X size={13} />
              </button>
            </div>

            <div className="flex gap-1 px-4 pb-2 overflow-x-auto">
              {TABS.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setTab(t.id)}
                  className={`px-3 py-1.5 rounded-lg text-[12px] whitespace-nowrap cursor-pointer ${
                    tab === t.id ? 'bg-inverse text-on-inverse font-semibold' : 'text-ink-5 hover:text-ink'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            {result && (
              <div className={`mx-4 mb-2 px-3 py-2 rounded-xl text-[12px] ${result.ok ? 'bg-ok/10 text-ok' : 'bg-danger/10 text-danger'}`}>
                {result.text}
              </div>
            )}

            <div className="px-4 pb-5 overflow-y-auto text-[12px] space-y-3">
              {!st && tab !== 'log' && <div className="text-ink-5">Загрузка…</div>}

              {st && tab === 'state' && (
                <div className="space-y-1.5 text-ink-3">
                  <Row k="Сборка" v={st.version_label || `V${st.version} · ${st.build}`} />
                  <Row k="Время (МСК)" v={`${formatDateTimeRu(st.clock.now_iso || st.clock.now)}, ${st.clock.weekday}`} />
                  <Row k="Сдвиг часов" v={st.clock.shifted ? `${st.clock.offset_minutes} мин` : 'нет'} warn={st.clock.shifted} />
                  <Row k="Учебная неделя" v={String(st.study_week)} />
                  <Row k="База данных" v={st.database} />
                  <Row k="Бот" v={st.bot_running ? 'запущен' : 'не запущен (нет BOT_TOKEN)'} warn={!st.bot_running} />
                  <Row k="Вы" v={`${st.user.role} · tg ${st.user.tg_id ?? '—'} · ${st.user.group}`} />
                  <Row k="Мой ответ в опросе" v={st.my_attendance || '—'} />
                  <Row k="Функции группы" v={Object.entries(st.features).map(([k, v]) => `${k}:${v ? 'on' : 'off'}`).join(' ') || '—'} />
                  <div className="pt-2 pb-1">
                    <button
                      type="button"
                      className={hudOn ? `${btn} !bg-inverse !text-on-inverse` : btn}
                      onClick={() => {
                        setBetaHudOn(!hudOn);
                        setResult({
                          ok: true,
                          text: !hudOn
                            ? 'HUD включён: чёрная полоса сверху с диагностикой'
                            : 'HUD выключен',
                        });
                      }}
                    >
                      {hudOn ? '● HUD поверх UI включён' : '○ Включить HUD (чёрная полоса)'}
                    </button>
                    <div className="text-[11px] text-ink-5 mt-1.5">
                      Версия сборки всегда на чёрной полосе сверху. HUD добавляет время, неделю, группу, опрос и флаги.
                    </div>
                  </div>
                  <div className="pt-1 text-ink-5">Пары «сегодня» по сдвинутым часам:</div>
                  {st.today_lessons.length === 0 && <div>нет пар</div>}
                  {st.today_lessons.map((l) => (
                    <div key={l.pair}>
                      {l.pair}) {l.start}–{l.end} · {l.subject}
                    </div>
                  ))}
                </div>
              )}

              {st && tab === 'clock' && (
                <div className="space-y-3">
                  <div className="text-ink-5">
                    Сейчас: <b className="text-ink">{formatDateTimeRu(st.clock.now_iso || st.clock.now)}</b>. Сдвиг применяется ко всему серверу: рассылки тестового бота,
                    опрос, архив ДЗ. Не включайте в боевом боте.
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {[-1440, -60, 60, 1440].map((m) => (
                      <button key={m} type="button" disabled={busy} className={btn} onClick={() => void clock({ shift_minutes: m })}>
                        {m > 0 ? '+' : '−'}
                        {Math.abs(m) >= 1440 ? `${Math.abs(m) / 1440} дн` : `${Math.abs(m) / 60} ч`}
                      </button>
                    ))}
                    <button type="button" disabled={busy} className={btn} onClick={() => void clock({ to_poll: true })}>
                      Момент рассылки опроса
                    </button>
                    <button type="button" disabled={busy} className={btn} onClick={() => void clock({ today_at: '0730' })}>
                      Сегодня 07:30
                    </button>
                    <button type="button" disabled={busy} className={btn} onClick={() => void clock({ today_at: '1900' })}>
                      Сегодня 19:00
                    </button>
                    <button type="button" disabled={busy} className={btnDanger} onClick={() => void clock({ reset: true })}>
                      Сбросить
                    </button>
                  </div>
                  <div className="flex flex-col gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <SiteDateField
                        value={setTime.slice(0, 10)}
                        onChange={(iso) => setSetTime(iso ? `${iso}T${(setTime.slice(11, 16) || '08:30')}` : '')}
                        className="flex-1 min-w-[9rem]"
                      />
                      <SiteTimePicker
                        value={setTime.slice(11, 16) || '08:30'}
                        onChange={(hm) => {
                          const day = setTime.slice(0, 10);
                          if (day) setSetTime(`${day}T${hm}`);
                        }}
                        minuteStep={1}
                      />
                    </div>
                    <button type="button" disabled={busy || !setTime} className={btn} onClick={() => void clock({ set_time: setTime })}>
                      Установить
                    </button>
                  </div>
                </div>
              )}

              {st && tab === 'actions' && (
                <div className="space-y-2">
                  <div className="text-ink-5">Сообщения приходят вам в Telegram (нужен привязанный аккаунт).</div>
                  <div className="grid grid-cols-2 gap-2">
                    {Object.entries(st.actions).map(([id, label]) => (
                      <button
                        key={id}
                        type="button"
                        disabled={busy}
                        className={id === 'run_tick' ? btnDanger : btn}
                        onClick={() => {
                          if (id === 'run_tick' && !window.confirm('Тик разошлёт реальные уведомления ВСЕМ, чьё время совпало. Продолжить?')) return;
                          void run(() => betaApi.action(id).then((r) => r.message), id.startsWith('reset'));
                        }}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {st && tab === 'data' && (
                <div className="space-y-3">
                  <div className="text-ink-5">
                    Демо-данные помечены «[BETA]» и создаются только для вашей группы: 3 ДЗ (одно на завтра к 1 паре с ГДЗ), 2 новости,
                    расписание на сегодня и завтра, метка дня, 2 пары журнала с вашими оценками.
                  </div>
                  <div className="text-ink-3">
                    Сейчас: ДЗ {st.demo.homework} · новости {st.demo.announcements} · расписание {st.demo.schedule} · пары журнала{' '}
                    {st.demo.lessons} · метки {st.demo.notices}
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      className={btn}
                      onClick={() => void run(() => betaApi.seed(activeGroup).then((r) => `Демо создано для ${r.group}`), true)}
                    >
                      Создать демо-данные
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      className={btnDanger}
                      onClick={() => {
                        if (!window.confirm('Удалить все данные с пометкой [BETA]? Реальные данные не затрагиваются.')) return;
                        void run(
                          () =>
                            betaApi.purge().then((r) => {
                              const n = Object.values(r.deleted).reduce((a, b) => a + b, 0);
                              return n ? `Удалено записей: ${n}` : 'Демо-данных не было';
                            }),
                          true
                        );
                      }}
                    >
                      Удалить демо
                    </button>
                  </div>
                </div>
              )}

              {tab === 'as' && (
                <div className="space-y-3">
                  <div className="text-ink-5">
                    Дневник и бот покажут систему глазами выбранного человека (оценки, опрос, роль). Действия пишутся от его имени.
                    Вернуться — «Выйти из роли». Сбрасывается при рестарте сервера.
                  </div>
                  {asUser && (
                    <button
                      type="button"
                      disabled={busy}
                      className={btnDanger}
                      onClick={() =>
                        void run(async () => {
                          await betaApi.as(null);
                          return 'Вернулись в свою роль';
                        }, true)
                      }
                    >
                      Выйти из роли ({asUser.name})
                    </button>
                  )}
                  <div className="flex flex-wrap gap-1">
                    {(
                      [
                        ['student', 'Студенты'],
                        ['staff', 'Старосты / преп.'],
                        ['admin', 'Админы'],
                        ['all', 'Все'],
                      ] as const
                    ).map(([id, label]) => (
                      <button
                        key={id}
                        type="button"
                        className={`px-2.5 py-1 rounded-lg text-[11px] cursor-pointer ${
                          asFilter === id ? 'bg-inverse text-on-inverse' : 'text-ink-5'
                        }`}
                        onClick={() => setAsFilter(id)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                  <div className="max-h-64 overflow-y-auto space-y-1">
                    {(() => {
                      const filtered = people.filter((p) => {
                        if (p.me) return false;
                        const roles = new Set<string>([p.role || 'student', ...(p.roles || [])]);
                        if (asFilter === 'student') {
                          return [...roles].some((r) => r === 'student' || r === 'vip');
                        }
                        if (asFilter === 'staff') {
                          return [...roles].some((r) =>
                            ['starosta', 'zam_starosta', 'teacher', 'curator'].includes(r),
                          );
                        }
                        if (asFilter === 'admin') {
                          return (
                            p.owner ||
                            [...roles].some((r) =>
                              ['admin', 'uch_otdel', 'director', 'founder'].includes(r),
                            )
                          );
                        }
                        return true;
                      });
                      if (!filtered.length) {
                        return (
                          <div className="text-[11px] text-ink-6 px-1 py-2">
                            Никого в этом фильтре. Переключите на «Все» или другой тип.
                          </div>
                        );
                      }
                      return filtered.map((p) => (
                        <button
                          key={p.id}
                          type="button"
                          disabled={busy}
                          className={`${btn} w-full text-left !justify-start`}
                          onClick={() =>
                            void run(async () => {
                              const r = await betaApi.as(p.id);
                              return r.as_user ? `Теперь: ${r.as_user.name}` : 'Готово';
                            }, true)
                          }
                        >
                          <span className="text-ink">{p.name}</span>
                          <span className="text-ink-5 ml-2">
                            {p.role}
                            {p.owner ? ' · создатель' : ''} · {p.group || '—'}
                          </span>
                        </button>
                      ));
                    })()}
                  </div>
                </div>
              )}

              {tab === 'log' && (
                <div className="space-y-2">
                  <div className="flex gap-2">
                    <button
                      type="button"
                      className={btn}
                      onClick={() => {
                        const text = log.map((l) => `${new Date(l.at).toLocaleTimeString()} ${l.text}`).join('\n');
                        void navigator.clipboard?.writeText(text).then(
                          () => showToast('Лог скопирован', 'success'),
                          () => showToast('Не удалось скопировать', 'error')
                        );
                      }}
                    >
                      <Copy size={12} className="inline mr-1" />
                      Копировать
                    </button>
                    <button type="button" className={btn} onClick={clearBetaLog}>
                      <Trash2 size={12} className="inline mr-1" />
                      Очистить
                    </button>
                  </div>
                  <div className="font-mono text-[11px] space-y-1">
                    {log.length === 0 && <div className="text-ink-5">Пусто</div>}
                    {[...log].reverse().map((l) => (
                      <div key={l.id} className={l.ok ? 'text-ink-4' : 'text-danger'}>
                        <span className="text-ink-6">{new Date(l.at).toLocaleTimeString()}</span> {l.text}
                        {l.ms !== undefined && <span className="text-ink-6"> · {l.ms} мс</span>}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
};

const Row: React.FC<{ k: string; v: string; warn?: boolean }> = ({ k, v, warn }) => (
  <div className="flex justify-between gap-3">
    <span className="text-ink-5 shrink-0">{k}</span>
    <span className={`text-right ${warn ? 'text-warn' : ''}`}>{v}</span>
  </div>
);
