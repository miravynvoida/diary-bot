import React, { useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { JournalProvider, useJournal } from './context/JournalContext';
import { PlatformSwitcher } from './components/common/PlatformSwitcher';
import { BsodOverlay } from './components/common/BsodOverlay';
import { MaintenanceOverlay } from './components/common/MaintenanceOverlay';
import { BetaOverlay } from './components/beta/BetaOverlay';
import { BannedOverlay } from './components/common/BannedOverlay';
import { ExpulsionOverlay } from './components/common/ExpulsionOverlay';
import { ExpulsionBanner } from './components/common/ExpulsionBanner';
import { OfflineOverlay } from './components/common/OfflineOverlay';
import { OfflineBanner } from './components/common/OfflineBanner';
import { InstallAppBanner } from './components/common/InstallAppBanner';
import { BootScreen, SetPasswordGate } from './components/common/BootScreen';
import { currentPlatform, getSessionToken } from './api/client';
import { JoinPage } from './components/join/JoinPage';
import { joinTokenFromPath } from './utils/joinPath';
import { Check, AlertCircle, Info, X } from 'lucide-react';

// Student Components
import { StudentHeader } from './components/student/StudentHeader';
import { CabinetView } from './components/student/CabinetView';
import { ScheduleView } from './components/student/ScheduleView';
import { HomeworkView } from './components/student/HomeworkView';
import { AttendanceView } from './components/student/AttendanceView';
import { MoreView } from './components/student/MoreView';
import { LibraryView } from './components/student/LibraryView';
import { ProfileView } from './components/student/ProfileView';
import { BottomNavBar } from './components/student/BottomNavBar';
import { NewsArchiveModal } from './components/student/NewsArchiveModal';

// Admin Components
import { AdminHeader } from './components/admin/AdminHeader';
import { AdminTabs } from './components/admin/AdminTabs';
import { JournalSec } from './components/admin/JournalSec';
import { UsersSec } from './components/admin/UsersSec';
import { AttendanceSec } from './components/admin/AttendanceSec';
import { HomeworkSec } from './components/admin/HomeworkSec';
import { ScheduleSec } from './components/admin/ScheduleSec';
import { OcrSec } from './components/admin/OcrSec';
import { AnnouncementsSec } from './components/admin/AnnouncementsSec';
import { MaterialsSec } from './components/admin/MaterialsSec';
import { TicketsSec } from './components/admin/TicketsSec';
import { AnalyticsSec } from './components/admin/AnalyticsSec';
import { ModesSec } from './components/admin/ModesSec';
import { RequirementsSec } from './components/admin/RequirementsSec';
import { StructureSec } from './components/admin/StructureSec';
import { StatsSec } from './components/admin/StatsSec';
import { AttendanceSanctionsSec } from './components/admin/AttendanceSanctionsSec';
import { PermissionsSec } from './components/admin/PermissionsSec';
import { PranksSec } from './components/admin/PranksSec';
import { WelcomeTour } from './components/common/WelcomeTour';
import { PrankOverlay } from './components/common/PrankOverlay';
import { BetaHud } from './components/beta/BetaHud';
import { StudentSideNav } from './components/student/StudentSideNav';
import { ApprovalsSec } from './components/admin/ApprovalsSec';
import { RolesSec } from './components/admin/RolesSec';
import { DisciplinesSec } from './components/admin/DisciplinesSec';

// Teacher Portal
import { TeacherPortal } from './components/teacher/TeacherPortal';
import { TeacherTopicsSec } from './components/teacher/TeacherTopicsSec';

const AdminSectionContent: React.FC = () => {
  const { activeAdminTab } = useJournal();

  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={activeAdminTab}
        initial={{ opacity: 0, y: 6 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -6 }}
        transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
      >
        {activeAdminTab === 'journal' && <JournalSec />}
        {activeAdminTab === 'codes' && <UsersSec initialTab="students" />}
        {activeAdminTab === 'teachers' && <UsersSec initialTab="teachers" />}
        {activeAdminTab === 'approvals' && <ApprovalsSec />}
        {activeAdminTab === 'attendance' && <AttendanceSec />}
        {activeAdminTab === 'hw' && <HomeworkSec />}
        {activeAdminTab === 'schedule' && <ScheduleSec />}
        {activeAdminTab === 'campus' && <ScheduleSec />}
        {activeAdminTab === 'ocr' && <OcrSec />}
        {activeAdminTab === 'news' && <AnnouncementsSec />}
        {(activeAdminTab === 'materials' || activeAdminTab === 'library') && <MaterialsSec />}
        {activeAdminTab === 'topics' && <TeacherTopicsSec />}
        {activeAdminTab === 'tickets' && <TicketsSec />}
        {activeAdminTab === 'analytics' && <AnalyticsSec />}
        {activeAdminTab === 'requirements' && <RequirementsSec />}
        {activeAdminTab === 'modes' && <ModesSec />}
        {activeAdminTab === 'structure' && <StructureSec />}
        {activeAdminTab === 'disciplines' && <DisciplinesSec />}
        {activeAdminTab === 'stats' && <StatsSec />}
        {activeAdminTab === 'permissions' && <PermissionsSec />}
        {activeAdminTab === 'pranks' && <PranksSec />}
        {activeAdminTab === 'attSanctions' && <AttendanceSanctionsSec />}
        {activeAdminTab === 'roles' && <RolesSec />}
      </motion.div>
    </AnimatePresence>
  );
};

const MainLayout: React.FC = () => {
  const {
    currentUser,
    isAdminView,
    forceStaffCabinet,
    adminShowHub,
    activeStudentTab,
    platformMode,
    toast,
    dismissToast,
  } = useJournal();

  const [isNewsArchiveOpen, setIsNewsArchiveOpen] = useState(false);

  const isWeb = platformMode === 'web';
  const containerClasses = {
    tg: 'max-w-md mx-auto min-h-screen px-3.5 sm:px-4 pt-3 pb-28',
    web: 'max-w-7xl mx-auto min-h-screen px-4 sm:px-6 lg:px-8 pt-5 pb-28 lg:pb-8',
  }[platformMode];

  const isTeacherRole =
    currentUser.role === 'teacher' || currentUser.role === 'curator';
  // Уч. отдел / директор / primary admin|founder — только кабинет управления.
  // Создатель со role=student остаётся в дневнике, пока сам не откроет «Кабинет».
  const showStaffCabinet = isAdminView || forceStaffCabinet;

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans select-none relative overflow-x-hidden">
      {/* Top Demo Platform & Role Switcher */}
      <PlatformSwitcher />
      <OfflineBanner />
      <InstallAppBanner />

      {/* Main Content Container */}
      <div className={`w-full flex-1 flex flex-col ${containerClasses}`}>
        {isTeacherRole ? (
          <TeacherPortal />
        ) : showStaffCabinet ? (
          <div className="space-y-4 flex-1 flex flex-col">
            <AdminHeader />

            {isWeb ? (
              <>
                {/* Desktop Web: Permanent Vertical Row Sidebar + Active Workspace */}
                <div className="hidden lg:flex lg:items-start lg:gap-6 flex-1">
                  <AdminTabs mode="sidebar" />
                  <div className="flex-1 min-w-0">
                    <AdminSectionContent />
                  </div>
                </div>

                {/* Narrow Web Viewport: Hub Row List -> Dedicated Section */}
                <div className="lg:hidden flex-1">
                  <AnimatePresence mode="wait">
                    {adminShowHub ? (
                      <motion.div
                        key="hub"
                        initial={{ opacity: 0, y: 6 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -6 }}
                        transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                      >
                        <AdminTabs mode="hub" />
                      </motion.div>
                    ) : (
                      <AdminSectionContent />
                    )}
                  </AnimatePresence>
                </div>
              </>
            ) : (
              /* TG / MAX Mini App: Clean Row Hub -> Dedicated Section */
              <div className="flex-1">
                <AnimatePresence mode="wait">
                  {adminShowHub ? (
                    <motion.div
                      key="hub"
                      initial={{ opacity: 0, y: 6 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: -6 }}
                      transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                    >
                      <AdminTabs mode="hub" />
                    </motion.div>
                  ) : (
                    <AdminSectionContent />
                  )}
                </AnimatePresence>
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-4 flex-1 flex flex-col">
            <StudentHeader />
            <ExpulsionBanner />

            <div className="flex-1 flex flex-col lg:flex-row lg:items-start lg:gap-6 min-w-0">
              {isWeb && (
                <div className="hidden lg:block">
                  <StudentSideNav onOpenNewsArchive={() => setIsNewsArchiveOpen(true)} />
                </div>
              )}
              <main className="flex-1 min-w-0">
                <AnimatePresence mode="wait">
                  <motion.div
                    key={activeStudentTab}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -6 }}
                    transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
                  >
                    {activeStudentTab === 'cabinet' && (
                      <CabinetView onOpenNewsArchive={() => setIsNewsArchiveOpen(true)} />
                    )}
                    {activeStudentTab === 'schedule' && <ScheduleView />}
                    {activeStudentTab === 'hw' && <HomeworkView />}
                    {activeStudentTab === 'attendance' && <AttendanceView />}
                    {activeStudentTab === 'more' && (
                      <MoreView onOpenNewsArchive={() => setIsNewsArchiveOpen(true)} />
                    )}
                    {activeStudentTab === 'library' && <LibraryView />}
                    {activeStudentTab === 'profile' && <ProfileView />}
                  </motion.div>
                </AnimatePresence>
              </main>
            </div>

            <div className={isWeb ? 'lg:hidden' : undefined}>
              <BottomNavBar />
            </div>
          </div>
        )}
      </div>

      {/* Global In-App Toast */}
      <AnimatePresence>
        {toast && (
          <motion.div
            key={toast.id}
            initial={{ opacity: 0, y: 16, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 12, scale: 0.97 }}
            transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
            className={`fixed z-50 left-1/2 -translate-x-1/2 ${
              showStaffCabinet || isTeacherRole ? 'bottom-5' : 'bottom-24'
            } w-[calc(100%-2rem)] max-w-md pointer-events-auto`}
          >
            <div className="surface-elevated rounded-2xl px-4 py-3 shadow-2xl border border-ov/10 flex items-center justify-between gap-3 text-xs">
              <div className="flex items-center gap-2.5 min-w-0">
                {toast.tone === 'success' && (
                  <Check size={15} className="text-ok shrink-0" />
                )}
                {toast.tone === 'error' && (
                  <AlertCircle size={15} className="text-danger shrink-0" />
                )}
                {toast.tone === 'info' && (
                  <Info size={15} className="text-ink-4 shrink-0" />
                )}
                <span className="text-ink font-medium leading-snug">
                  {toast.message}
                </span>
              </div>
              <button
                onClick={dismissToast}
                className="text-ink-6 hover:text-ink transition-colors cursor-pointer shrink-0 p-0.5"
                aria-label="Закрыть уведомление"
              >
                <X size={14} />
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Modals & Overlays */}
      <NewsArchiveModal
        isOpen={isNewsArchiveOpen}
        onClose={() => setIsNewsArchiveOpen(false)}
      />

      <WelcomeTour />
      <BetaHud />
      <PrankOverlay />
      <BannedOverlay />
      <MaintenanceOverlay />
      <ExpulsionOverlay />
      <OfflineOverlay />
      <BsodOverlay />
      <BetaOverlay />
    </div>
  );
};

const AppGate: React.FC = () => {
  const { bootStatus, bootMessage, retryBoot, currentUser, reloadMe, asUser, isBetaTester } =
    useJournal();

  if (bootStatus !== 'ready') {
    return <BootScreen status={bootStatus} message={bootMessage} onRetry={retryBoot} />;
  }
  // Пароль — только обычный веб-вход «за себя». Telegram/MAX, бета и «войти как» — без экрана
  // (иначе бета-кнопка пропадает и тестировщика просят пароль чужого профиля).
  const forcePassword =
    Boolean(currentUser.needsPassword) &&
    currentPlatform() === 'web' &&
    Boolean(getSessionToken()) &&
    !asUser &&
    !isBetaTester;

  if (forcePassword) {
    return (
      <SetPasswordGate
        login={currentUser.login}
        onDone={() => {
          void reloadMe();
        }}
      />
    );
  }
  return <MainLayout />;
};

export default function App() {
  const joinToken = joinTokenFromPath(window.location.pathname);
  if (joinToken) {
    return <JoinPage token={joinToken} />;
  }
  return (
    <JournalProvider>
      <AppGate />
    </JournalProvider>
  );
}
