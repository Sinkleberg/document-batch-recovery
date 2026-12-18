import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { FileBlob, SpreadsheetFile, Workbook } from '@oai/artifact-tool';

const [file, output, previewDir] = process.argv.slice(2);
if (!file || !output || !previewDir) throw new Error('Usage: node build_workbook.mjs data.json output.xlsx preview-folder');
const data = JSON.parse(await fs.readFile(file, 'utf8'));
const workbook = Workbook.create();
const summary = workbook.worksheets.add('Summary');
const queue = workbook.worksheets.add('Exception queue');
const records = workbook.worksheets.add('Page register');
const font = { name: 'Aptos', size: 10, color: '#163329' };
const header = { fill: '#e4ece4', font: { ...font, bold: true }, rowHeight: 23,
  verticalAlignment: 'center', horizontalAlignment: 'center' };
const money = '"$"#,##0.00;("$"#,##0.00);"$"0.00';
const usd = cents => cents === null ? null : cents / 100;
const columnName = index => String.fromCharCode(66 + index);

function setup(sheet, title, widths, lastRow) {
  const last = columnName(widths.length - 1);
  sheet.showGridLines = false;
  sheet.getRange('A:A').format.columnWidth = 2;
  for (const [index, width] of widths.entries()) {
    const col = columnName(index);
    sheet.getRange(col + ':' + col).format.columnWidth = width;
  }
  sheet.getRange('B2:' + last + lastRow).format = { font, verticalAlignment: 'center', rowHeight: 17 };
  sheet.getRange('A2').values = [['x']];
  sheet.getRange('A2').format.font = { ...font, color: '#99a99d' };
  sheet.getRange('B2').values = [[title]];
  sheet.getRange('B2').format.font = { ...font, size: 26, color: '#234333', bold: true };
  sheet.getRange('B2').format.rowHeight = 39;
  sheet.getRange('B2:' + last + '2').format.borders = { bottom: { style: 'thin', color: '#b8c7b5' } };
  sheet.getRange('B3').values = [[sheet.name]];
  return last;
}

function table(sheet, end, names, rows, name) {
  const last = 6 + rows.length;
  sheet.getRange('B6:' + end + last).values = [names, ...rows];
  const tableRef = sheet.tables.add('B6:' + end + last, true, name);
  tableRef.style = 'TableStyleLight1';
  tableRef.showFilterButton = true;
  sheet.getRange('B6:' + end + '6').format = header;
  sheet.freezePanes.freezeRows(6);
  return last;
}

const items = data.rows;
const exclusions = items.filter(row => row.disposition !== 'CLEAR');
setup(summary, 'Batch recovery controls', [30,19,19,17,20], 28);
summary.getRange('B5').values = [['Fictional batch. Document values in USD.']];
summary.getRange('B5').format.font = { ...font, italic: true, color: '#4d6959' };
summary.getRange('B6:F6').values = [['Source reconciliation','Workbook','Independent result','Difference','Check']];
summary.getRange('B6:F6').format = header;
summary.getRange('B7:B11').values = [
  ['Physical pages'], ['Pages cleared'], ['Review holds'], ['Duplicates excluded'], ['Cleared document value'],
];

const rEnd = setup(records, 'Physical page register', [21,8,16,13,12,16,15,15,15,16], 7 + items.length);
const rLast = table(records, rEnd, ['Source PDF','Page','Reference','Account','Type','Date (ISO)','Net','Tax','Printed total','Disposition'],
  items.map(row => [row.file,row.page,row.ref,row.account,row.kind,row.date,usd(row.net_cents),
                    usd(row.tax_cents),usd(row.total_cents),row.disposition]), 'PhysicalPages');
records.getRange('D7:E' + rLast).setNumberFormat('@');
records.getRange('G7:G' + rLast).setNumberFormat('@');
records.getRange('H7:J' + rLast).setNumberFormat(money);
records.getRange('H7:J' + rLast).format.horizontalAlignment = 'right';

const qEnd = setup(queue, 'Pages excluded from clearance', [21,8,16,16,15,45,17,28], 7 + exclusions.length);
const qLast = table(queue, qEnd, ['Source PDF','Page','Reference','Disposition','Printed total','Reason','Unreadable fields','Related source'],
  exclusions.map(row => [row.file,row.page,row.ref,row.disposition,usd(row.total_cents),row.reason,
    row.usability || null,row.linked_source ? row.linked_source[0] + ' p.' + row.linked_source[1] : null]), 'ExcludedPages');
queue.getRange('D7:D' + qLast).setNumberFormat('@');
queue.getRange('F7:F' + qLast).setNumberFormat(money);
queue.getRange('F7:F' + qLast).format.horizontalAlignment = 'right';
queue.getRange('G7:I' + qLast).format.wrapText = true;
queue.getRange('B7:I' + qLast).format.rowHeight = 30;

const target = [data.summary.pages, data.summary.eligible, data.expected_holds, data.expected_duplicates,
                data.money.expected_cleared_cents / 100];
const sheetRef = "'Page register'!";
summary.getRange('C7:C11').formulas = [
  ['=COUNTA(' + sheetRef + 'B7:B' + rLast + ')'],
  ['=COUNTIF(' + sheetRef + 'K7:K' + rLast + ',"CLEAR")'],
  ['=COUNTIF(' + sheetRef + 'K7:K' + rLast + ',"HOLD")'],
  ['=COUNTIF(' + sheetRef + 'K7:K' + rLast + ',"DUPLICATE")'],
  ['=ROUND(SUMIF(' + sheetRef + 'K7:K' + rLast + ',"CLEAR",' + sheetRef + 'J7:J' + rLast + '),2)'],
];
summary.getRange('D7:D11').values = target.map(value => [value]);
for (let row = 7; row <= 11; row++) {
  summary.getRange('E' + row).formulas = [['=ROUND(C' + row + '-D' + row + ',2)']];
  summary.getRange('F' + row).formulas = [['=IF(E' + row + '=0,"MATCH","REVIEW")']];
}
summary.getRange('C7:F11').format.horizontalAlignment = 'right';
summary.getRange('C11:E11').setNumberFormat(money);
summary.getRange('F7:F11').conditionalFormats.addCustom('$E7<>0', {
  fill: '#f6e3da', font: { color: '#803824', bold: true },
});
summary.getRange('B14:D14').values = [['Recovery step','Pages','Observed result']];
summary.getRange('B14:D14').format = header;
summary.getRange('B15:D17').values = [
  ['Saved before process exit',data.proof.committed,'Checkpoint rows retained'],
  ['Processed on resume',data.proof.processed,'No pages missing'],
  ['Processed on replay',data.proof.no_op,'Database and export unchanged'],
];
summary.getRange('B20:D20').values = [['Cleared value bridge','USD','Basis']];
summary.getRange('B20:D20').format = header;
summary.getRange('B21:B25').values = [['Eligible document value'],['Eligible value held'],['Expected value of cleared pages'],
                                        ['Observed value of cleared pages'],['Cleared-value variance']];
summary.getRange('C21:C22').values = [[data.bridge.eligible_cents / 100],[data.bridge.eligible_held_cents / 100]];
summary.getRange('C23:C25').formulas = [['=ROUND(C21-C22,2)'],['=C11'],['=ROUND(C24-C23,2)']];
summary.getRange('D21:D22').values = [['Independent key'],[data.bridge.eligible_held_pages + ' eligible holds']];
summary.getRange('C21:C25').setNumberFormat(money);
summary.getRange('C21:C25').format.horizontalAlignment = 'right';
summary.getRange('B27').values = [['Changed input']];
summary.getRange('C27').values = [[data.proof.changed_input_rejected ? 'Rejected' : 'Review']];

const outputFile = await SpreadsheetFile.exportXlsx(workbook);
await outputFile.save(output);
const saved = await SpreadsheetFile.importXlsx(await FileBlob.load(output));
assert.deepEqual(saved.worksheets.items.map(tab => tab.name), ['Summary','Exception queue','Page register']);
const checks = saved.worksheets.getItem('Summary');
const examined = checks.getRange('C7:F11').values;
assert.equal(checks.getRange('C25').values[0][0], data.bridge.clear_variance_cents / 100);
assert.equal(examined[0][0], data.summary.pages);
assert.equal(examined[1][0], data.counts.CLEAR);
assert.equal(examined[2][0], data.counts.HOLD);
assert.equal(examined[3][0], data.counts.DUPLICATE);
assert.equal(examined[4][0], data.money.actual_cleared_cents / 100);
assert.ok(examined.every(([actual, expected, delta, status]) =>
  delta === Math.round((actual - expected) * 100) / 100 && status === (delta === 0 ? 'MATCH' : 'REVIEW')));
const active = saved.worksheets.getItem('Page register');
const offset = items.findIndex(row => row.disposition === 'CLEAR' && row.total_cents > 0);
assert.equal(active.getRange('D' + (7 + offset)).values[0][0], items[offset].ref);
active.getRange('K' + (7 + offset)).values = [['HOLD']];
assert.equal(checks.getRange('C8').values[0][0], data.counts.CLEAR - 1);
assert.equal(checks.getRange('C11').values[0][0], (data.money.actual_cleared_cents - items[offset].total_cents) / 100);
await fs.mkdir(previewDir, { recursive: true });
for (const [name, range, slug] of [
  ['Summary','A1:F28','summary'], ['Exception queue','A1:I12','queue'], ['Page register','A1:K13','records'],
]) {
  const preview = await workbook.render({ sheetName: name, range, scale: 1.2, format: 'png' });
  await fs.writeFile(path.join(previewDir, slug + '.png'), new Uint8Array(await preview.arrayBuffer()));
}
console.log(JSON.stringify({ pages: items.length, reviewRows: exclusions.length,
  leadingZeroKey: true, statusEditRecalculated: true, reopened: true, summaryReconciliations: examined.map(row => row[3]) }));
