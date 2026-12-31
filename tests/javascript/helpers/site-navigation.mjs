import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { parseRoute } from '../../../app/research_web/ui/core.mjs';
import { resolveSettingsSection } from '../../../app/research_web/ui/settings.mjs';
import { primaryRailModel } from '../../../app/research_web/ui/shell.mjs';

// Expected destinations are independent of the application's navigation catalog.
const owner = { id: 'owner', username: 'owner', role: 'admin', primary: true };
const member = { id: 'member', username: 'member', role: 'user', primary: false };
const admin = { ...owner, id: 'admin', primary: false };
const assets = ['#/assets/search', '#/assets'];
const skills = ['skill', 'skill&view=mine', 'connector', 'connector&view=market', 'connector&view=connections']
  .map(kind => `#/skills?kind=${kind}`);
const settings = ['general', 'appearance', 'chart', 'data', 'knowledge', 'channels', 'local', 'hot', 'model',
  'operations', 'agents', 'plugins', 'progress', 'legacy'].map(id => `#/settings/${id}`);
const management = ['#/settings/users', '#/settings/security'];
const restricted = ['#/reports?view=team', '#/reports?view=local', '#/reports?view=templates'];
const reports = ['#/reports', ...restricted, '#/reports?view=library'];
const intel = ['discovery', 'search', 'chain', 'timeline'].map(id => `#/intel/${id}`);
const strategy = ['macro', 'cockpit', 'journal', 'etf', 'methods'].map(id => `#/simulation/${id}`);
const logic = ['#/frameworks', '#/frameworks/themes', '#/frameworks/entities'];

function* group(account, parent, menu, details = []) {
  for (const [hash, current] of [...menu.map(href => [href, href]), ...details]) {
    yield { account, hash, parent, menu, current };
  }
}

export const fingptWorkbenchHref = '#/fingpt?view=projects&rsi=evidence';

export const fingptDestinations = [
  ['ask', '新建研究', '#/fingpt?view=ask'],
  ['rsi-workbench', '策略研究工作台', fingptWorkbenchHref],
  ['projects', '研究项目', '#/fingpt?view=projects'],
];

export const assetsDockMenu = ['#/assets/search', '#/assets'];
export const skillsDockMenu = ['#/skills?kind=skill', '#/skills?kind=connector'];
export const reportsDockMenu = ['#/reports', '#/reports?view=local'];

function mapSkillsDockCurrent(current) {
  if (['#/skills?kind=skill', '#/skills?kind=skill&view=mine'].includes(current)) {
    return '#/skills?kind=skill';
  }
  if (['#/skills?kind=connector', '#/skills?kind=connector&view=market', '#/skills?kind=connector&view=connections'].includes(current)) {
    return '#/skills?kind=connector';
  }
  return undefined;
}

export const rsiDestinations = [
  ['evidence', '原文证据'], ['coverage', '数据核验'], ['reproduction', '策略复现'], ['review', '研究验收'],
  ['backtest', '账户回测'], ['simulation', '模拟运行'], ['improvement', '策略改进'], ['inbox', '独立复核'],
  ['controls', '全局急停'],
].map(([id, label]) => [`rsi-${id}`, label, `#/fingpt?view=projects&rsi=${id}`]);

export function* siteCases() {
  const fingpt = fingptDestinations.map(([, , href]) => href);
  const rsi = rsiDestinations.map(([, , href]) => href);
  yield* group(member, fingpt[0], fingpt, [
    ['#/fingpt?project=default&view=projects', fingpt[2]],
    ...rsi.filter(href => href !== fingptWorkbenchHref).map(href => [href, fingptWorkbenchHref]),
  ]);
  // Carry the selected project across research stages to the unified workbench entry.
  const scopedWorkbench = `${fingptWorkbenchHref}&draft_id=project-1`;
  for (const href of rsi) {
    yield { account: member, hash: `${href}&draft_id=project-1`, parent: fingpt[0],
      menu: ['#/fingpt?view=ask', scopedWorkbench, '#/fingpt?view=projects'], current: scopedWorkbench };
  }
  const market = ['#/market', '#/market?view=ranking', '#/market?view=sectors'];
  yield* group(member, market[0], market, [
    ['#/market?x=1&view=ranking', market[1]], ['#/market?x=1&view=sectors', market[2]],
    ['#/market?view=dashboard&x=1', market[0]], ['#/market?view=overview', market[0]],
    ['#/market?view=quotes&board_id=BK0420', market[0]],
  ]);
  yield* group(member, assets[0], assets, [
    ['#/assets/search?asset=600000&view=news', assets[0]], ['#/assets?tab=watchlist', assets[1]],
    ['#/assets?asset=600000&view=announcements', assets[1]], ['#/assets/indexes?asset=000001', assets[1]],
  ]);
  for (const row of group(member, '#/skills', skills, [
    ['#/skills?kind=method', skills[0]], ['#/skills?view=mine&kind=workflow', skills[1]],
    ['#/skills?kind=tool', skills[2]], ['#/skills?view=connections&kind=data', skills[4]],
  ])) {
    yield {
      ...row,
      dockMenu: skillsDockMenu,
      dockCurrent: mapSkillsDockCurrent(row.current),
    };
  }
  for (const row of group(owner, '#/reports', reports, [
    ['#/reports?view=desk', reports[0]], ['#/reports?source_id=sample&view=local&version=A', reports[2]],
    ['#/reports?filter=all&view=templates', reports[3]], ['#/reports/local?source_id=sample&version=A', reports[2]],
  ])) {
    yield {
      ...row,
      dockMenu: reportsDockMenu,
      dockCurrent: row.current === '#/reports?view=local' ? '#/reports?view=local' : '#/reports',
    };
  }
  for (const account of [member, admin]) {
    for (const row of group(account, restricted[1], restricted, [
      ['#/reports/local?source_id=sample&version=A', restricted[1]],
      ['#/reports', restricted[1]], ['#/reports?view=desk', restricted[1]], ['#/reports?view=library', restricted[1]],
    ])) {
      yield {
        ...row,
        dockMenu: null,
        dockCurrent: undefined,
      };
    }
  }
  yield* group(owner, settings[0], [...settings, ...management, '#/history'], [
    ['#/settings/system', settings[0]], ['#/operations', '#/settings/operations'],
    ['#/progress/changelog', '#/settings/progress'], ['#/progress', '#/settings/progress'],
  ]);
  yield* group(member, settings[0], [...settings, '#/history'], [['#/settings/security', settings[0]]]);
  yield* group(member, intel[0], intel, [['#/intel', intel[0]], ['#/intel/search?kind=research', intel[1]]]);
  yield* group(member, strategy[0], strategy, strategy.map(href => [`${href}/`, href]).concat([
    ['#/simulation/journal/?x=1', '#/simulation/journal'],
  ]));
  yield* group(member, logic[0], logic, [
    ['#/frameworks?intake=1', logic[0]], ['#/frameworks/themes/weekly', logic[1]], ['#/frameworks/entities/example', logic[2]],
  ]);
  for (const parent of ['#/today', '#/delivery', '#/topics', '#/account']) yield { account: member, parent, hash: parent };
  yield { account: null, hash: settings[0], parent: settings[0] };
}

// Legacy workspaces may retain their own tabs, but the Dock only offers current destinations.
export function* archivedDockCases() {
  for (const hash of ['#/intel/hot', '#/intel/signals', '#/aihot/daily']) {
    yield { account: member, hash, parent: intel[0], menu: intel };
  }
  for (const view of ['strategies', 'etf-legacy', 'events', 'scores']) {
    yield { account: member, hash: `#/simulation/${view}`, parent: strategy[0], menu: strategy };
  }
}

// Exercise the app's actual rail construction before and after the connection catalog loads.
export function* connectionCases() {
  const app = readFileSync(new URL('../../../app/research_web/ui/app.mjs', import.meta.url), 'utf8');
  const section = app.match(/function currentSettingsSection\(\) \{[\s\S]*?\n\}/)[0];
  const options = app.match(/const rail = \{[\s\S]*?\n    \};/)[0];
  const paint = app.match(/rail:\s*(primaryRailModel\([^\n]*\)),/)[1];
  const sources = [{ id: 'local_cache', group: 'local' }, { id: 'mysql', group: 'professional' }];
  for (const [hash, catalogSources, expected] of [
    ['#/settings?connection=local_cache', [], 'data'],
    ['#/settings?connection=local_cache', sources, 'local'],
    ['#/settings?connection=mysql', sources, 'data'],
    ['#/settings/data?connection=local_cache', sources, 'data'],
  ]) {
    const rail = runInNewContext(`${section}\n${options}\n${paint}`, {
      state: { route: parseRoute(hash) }, catalog: { connections: { sources: catalogSources } },
      __RWB_ACCOUNT__: member, resolveSettingsSection, primaryRailModel, nativeFinGPT: () => false, qaActive: () => false,
    });
    yield { account: member, hash, parent: settings[0], menu: [...settings, '#/history'], current: `#/settings/${expected}`, rail };
  }
}
