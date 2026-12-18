/** Лёгкий канал: WelcomeTour → TeacherPortal (локальные вкладки). */
export const TOUR_NAV_EVENT = 'journal-tour-nav';

export function emitTourNav(section: string) {
  window.dispatchEvent(new CustomEvent(TOUR_NAV_EVENT, { detail: section }));
}
