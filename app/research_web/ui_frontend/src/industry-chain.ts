type Company = { name: string; code: string; source: string; storageSource?: string };
type Stage = { id: string; name: string; codes: string[] };
type Chain = { id: string; name: string; stages: Stage[] };
export type Snapshot = { date: string; companies: Company[]; chains: Chain[] };

const nonempty = (value: unknown) => typeof value === 'string' && value.trim().length > 0;
const https = (value: string) => nonempty(value) && new URL(value).protocol === 'https:';

function uniqueIds(rows: { id: string }[]) {
  return rows.length > 0 && rows.every(row => nonempty(row.id)) && new Set(rows.map(row => row.id)).size === rows.length;
}

export function validateSnapshot(data: Snapshot) {
  const codes = new Set(data.companies.map(c => c.code));
  if (!nonempty(data.date) || !codes.size || codes.size !== data.companies.length ||
    !data.companies.every(c => nonempty(c.name) && nonempty(c.code) && https(c.source) &&
      (c.storageSource === undefined || https(c.storageSource))) ||
    !uniqueIds(data.chains) || !data.chains.every(c => nonempty(c.name) && uniqueIds(c.stages) &&
      c.stages.every(s => nonempty(s.name) && s.codes.length && s.codes.every(code => codes.has(code))))) {
    throw new Error('Invalid chain snapshot');
  }
  return data;
}

export function chainSelection(data: Snapshot, hash?: string) {
  const params = new URLSearchParams(hash?.split('?')[1]);
  const positions = data.chains.flatMap(chain => chain.stages.map(stage => ({ chain, stage })));
  const company = data.companies.find(c => c.code === params.get('company'));
  const memberships = positions.filter(p => company && p.stage.codes.includes(company.code));
  const chain = data.chains.find(c => c.id === params.get('chain')) ?? memberships[0]?.chain ?? data.chains[0];
  const stage = chain.stages.find(s => s.id === params.get('stage'));
  const current = memberships.find(p => p.chain === chain && (!stage || p.stage === stage));
  const invalid = (params.has('chain') && params.get('chain') !== chain.id) ||
    (params.has('stage') && !stage) || (params.has('company') && !current);
  return { positions, company, memberships, chain, stage, current, invalid };
}
