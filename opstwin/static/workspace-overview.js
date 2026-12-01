import { button, cardHead, date, empty, esc, metric, money, pill, smallLink, table, target } from './ui.js';

export function departmentOverview(data, permitted) {
    if (!data) return '';
    const cards = data.sections.filter(section => permitted(section.route)).map(section =>
        `<section class="card">${cardHead(section.name, '', smallLink('Open', 'nav', target(section.route)))}
        <dl class="overview-figures">${Object.entries(section.figures).map(([label, value]) =>
            `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl></section>`);
    if (data.forecast && permitted('analytics')) {
        const { forecast_minor, currency, next_month, method } = data.forecast;
        const estimate = forecast_minor == null ? 'Awaiting order history' : money(forecast_minor, currency);
        cards.push(`<section class="card">${cardHead('Sales forecast', '', smallLink('Open', 'nav', target('analytics')))}
            <dl class="overview-figures"><div><dt>${esc(next_month)}</dt><dd>${esc(estimate)}</dd></div></dl>
            <p class="overview-note">${esc(method)}</p></section>`);
    }
    return `<section class="overview-section" aria-labelledby="department-heading"><h2 id="department-heading">Business operations</h2>
        <div class="overview-departments">${cards.join('')}</div></section>`;
}

export function financeOverview(finance, permitted, zone) {
    const heading = '<h2 id="finance-heading">Finance &amp; Approvals</h2>';
    if (!finance) return '';
    if (finance.error) {
        return `<section class="overview-section" aria-labelledby="finance-heading">${heading}
            <div class="card">${empty('Finance could not load', finance.error, 'circle-alert')}
            <div class="overview-retry">${button('Refresh overview', 'refresh')}</div></div></section>`;
    }
    const { currency, financialSummary: totals, kpis, pendingApprovals, outstandingInvoices, expensesByCategory } = finance;
    const amount = (value, code = currency) => money(Math.round(Number(value) * 100), code);
    const figures = [];
    if (permitted('finance-invoices') && totals.totalInvoiced !== undefined) {
        figures.push(
            metric('Total invoiced', amount(totals.totalInvoiced), `Non-void invoices · ${currency}`, 'clipboard-list', 'blue', 'finance-invoices'),
            metric('Collected', amount(totals.totalCollected), `Recorded payments · ${currency}`, 'hand-coins', 'green', 'finance-invoices'),
            metric('Outstanding', amount(kpis.totalOutstandingAmount), `${kpis.outstandingInvoicesCount} open invoices · ${currency}`, 'clock-3', 'amber', 'finance-invoices'),
        );
    }
    figures.push(metric('Pending approvals', kpis.pendingApprovalsCount, 'Requests still awaiting a decision', 'list-checks', 'amber', 'finance-approvals'));

    const activity = [
        ['Quotations', finance.quotations, 'finance-quotes'],
        ['Bills awaiting approval or payment', finance.bills, 'finance-vendor-bills'],
        ['Posted journals', finance.journals, 'finance-ledger'],
        ['Unread Finance notifications', kpis.unreadNotificationsCount, 'finance-notifications'],
    ].filter(([, value, route]) => value != null && permitted(route));
    const shortcuts = `<section class="card">${cardHead('Finance activity')}
        <dl class="overview-figures">${activity.map(([label, value, route]) =>
        `<div><dt>${smallLink(label, 'nav', target(route))}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl></section>`;
    const spending = `<section class="card table-panel">${cardHead('Expenses', `Approved or reimbursed ${amount(totals.totalApprovedExpenses)} · Pending ${amount(totals.totalPendingExpenses)}`,
        smallLink('View expenses', 'nav', target('finance-expenses')))}
        ${table(['Category', 'Recorded spend'], expensesByCategory.map(item => [
            esc(item.category.replaceAll('_', ' ').toLowerCase()), esc(amount(item.amount)),
        ]), 'No expenses recorded')}</section>`;
    const invoices = permitted('finance-invoices') ?
        `<section class="card table-panel">${cardHead('Outstanding invoices', 'Up to 10 invoices by due date',
            smallLink('View invoices', 'nav', target('finance-invoices')))}
        ${table(['Invoice', 'Customer', 'Due', 'Status', 'Balance'], outstandingInvoices.map(item => [
            esc(item.invoiceNumber), esc(item.clientName), esc(date(item.dueDate, zone)), pill(item.status.replaceAll('_', ' ').toLowerCase()),
            esc(amount(item.balanceAmount, item.currency)),
        ]), 'No outstanding invoices')}</section>` : '';
    const pending = `<section class="card table-panel">${cardHead('Awaiting approval', 'Up to 10 recent requests',
        smallLink('Open approvals', 'nav', target('finance-approvals')))}
        ${table(['Request', 'Requested by', 'Amount'], pendingApprovals.map(item => [
            esc(item.expense?.title ?? (item.bill ? `${item.bill.vendorName} · ${item.bill.billNumber}` : 'Approval request')),
            esc(item.requester?.fullName),
            esc(item.expense ? amount(item.expense.amount, item.expense.currency) :
                item.bill ? amount(item.bill.totalAmount, item.bill.currency) : '—'),
        ]), 'No requests awaiting approval')}</section>`;
    return `<section class="overview-section" aria-labelledby="finance-heading">${heading}
        <div class="metrics" aria-label="Finance metrics">${figures.join('')}</div>
        <div class="overview-finance-grid">${invoices}${pending}${spending}${shortcuts}</div></section>`;
}
