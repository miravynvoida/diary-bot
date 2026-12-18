import test from 'node:test';
import assert from 'node:assert/strict';
import {
  normalizeMaintenanceConfig,
  isFullSiteMaintenanceActive,
  isModuleMaintenanceActive,
  getActiveMaintenanceSectionsList,
} from './portalHelpers';

test('normalizeMaintenanceConfig merges partial legacy objects safely', () => {
  const normalized = normalizeMaintenanceConfig({ enabled: true, mode: 'emergency' });
  assert.equal(normalized.enabled, true);
  assert.equal(normalized.mode, 'emergency');
  assert.equal(normalized.untilText, 'до 18:00 МСК');
  assert.equal(normalized.targets.fullSite, true);
  assert.equal(normalized.targets.schedule, true);
});

test('isFullSiteMaintenanceActive respects fullSite, admin view, and teacher role', () => {
  const cfg = normalizeMaintenanceConfig({
    enabled: true,
    targets: {
      fullSite: true,
      grades: true,
      schedule: true,
      homework: true,
      attendance: true,
      materials: true,
      tickets: true,
    },
  });

  assert.equal(isFullSiteMaintenanceActive(cfg, false, 'student'), true);
  assert.equal(isFullSiteMaintenanceActive(cfg, true, 'starosta'), false);
  assert.equal(isFullSiteMaintenanceActive(cfg, false, 'teacher'), false);
  assert.equal(isFullSiteMaintenanceActive(cfg, false, 'admin'), false);
  assert.equal(isFullSiteMaintenanceActive(cfg, false, 'starosta'), true);

  const partialCfg = normalizeMaintenanceConfig({
    enabled: true,
    targets: { ...cfg.targets, fullSite: false },
  });
  assert.equal(isFullSiteMaintenanceActive(partialCfg, false, 'student'), false);
});

test('isModuleMaintenanceActive disables only targeted modules for students', () => {
  const cfg = normalizeMaintenanceConfig({
    enabled: true,
    targets: {
      fullSite: false,
      grades: false,
      schedule: true,
      homework: true,
      attendance: false,
      materials: false,
      tickets: true,
    },
  });

  assert.equal(isModuleMaintenanceActive(cfg, 'schedule', false, 'student'), true);
  assert.equal(isModuleMaintenanceActive(cfg, 'homework', false, 'vip'), true);
  assert.equal(isModuleMaintenanceActive(cfg, 'grades', false, 'student'), false);
  assert.equal(isModuleMaintenanceActive(cfg, 'tickets', false, 'teacher'), false);
  assert.equal(isModuleMaintenanceActive(cfg, 'schedule', true, 'admin'), false);

  assert.deepEqual(getActiveMaintenanceSectionsList(cfg), [
    'Расписание пар',
    'Домашние задания',
    'Обращения и тикеты',
  ]);
});
