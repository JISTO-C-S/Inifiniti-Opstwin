/* Optional Chromium end-to-end smoke test. Requires Playwright. */
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtemp, rm } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const url = 'http://127.0.0.1:8175';
const password = 'Strong Testing Password 2026';
const label = (page, name) => page.getByLabel(name, { exact: true });
const action = (page, name) => page.getByRole('button', { name, exact: true });
const heading = (page, name) => page.getByRole('heading', { name, exact: true });
const visible = locator => locator.waitFor({ state: 'visible', timeout: 6000 });
const submit = (page, name) => action(page.getByRole('dialog'), name).click();

async function waitForServer(server) {
    for (let attempt = 0; attempt < 55; attempt++) {
        if (server.exitCode != null) throw new Error('Test server exited.');
        try {
            if ((await fetch(url + '/api/v1/health')).ok) return;
        } catch { /* Wait for the test server to finish startup. */ }
        await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw new Error('Server startup timed out.');
}

async function sampleWorkspace(browser, errors) {
    const demo = await browser.newPage({ viewport: { width: 1440, height: 960 } });
    demo.on('pageerror', error => errors.push(error.message));
    await demo.goto(url);
    await action(demo, 'Open demo workspace').click();
    await visible(heading(demo, 'Welcome back, Alex'));
    await visible(heading(demo, 'Lead pipeline'));
    await visible(heading(demo, 'Sales action queue'));
    assert.equal(await demo.locator('.metrics button').count(), 4);
    if (process.env.OPSTWIN_QA_SCREENSHOT) {
        await demo.screenshot({ path: process.env.OPSTWIN_QA_SCREENSHOT });
    }
    await demo.setViewportSize({ width: 390, height: 844 });
    assert.equal(await demo.evaluate(() => document.documentElement.scrollWidth), 390);
    await action(demo, 'Toggle navigation').click();
    await demo.locator('.side-nav').getByRole('button', { name: 'Customers', exact: true }).click();
    await visible(heading(demo, 'Customers'));
    assert.equal(await demo.evaluate(() => document.documentElement.scrollWidth), 390);
    await demo.context().close();
}

async function userWorkflow(browser, errors) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
    page.on('pageerror', error => errors.push(error.message));
    page.setDefaultTimeout(7000);
    await page.goto(url);
    await action(page, 'Create a company workspace').click();
    await label(page, 'Company name').fill('Vertex Software');
    await label(page, 'Your name').fill('Owner One');
    await label(page, 'Work email').fill('owner-one@example.test');
    await label(page, 'Password').fill(password);
    await action(page, 'Create your workspace').click();
    await visible(heading(page, 'Welcome back, Owner'));

    await action(page, 'Team & access').click();
    await action(page, 'Invite employee').click();
    await label(page, 'Work email').fill('employee@example.test');
    await label(page, 'Workspace role').selectOption('sales');
    await submit(page, 'Create invitation');
    const invite = await label(page, 'Invitation link').inputValue();
    await action(page, 'Close').click();

    const sales = await browser.newPage();
    sales.on('pageerror', error => errors.push(error.message));
    await sales.goto(invite);
    await label(sales, 'Name (new accounts)').fill('Sales Colleague');
    await label(sales, 'Password').fill(password);
    await action(sales, 'Join your workspace').click();
    await visible(heading(sales, 'Welcome back, Sales'));
    assert.equal(await action(sales, 'Team & access').count(), 0);

    await action(page, 'Customers').click();
    await action(page, 'Add customer').click();
    await label(page, 'Company name').fill('Northwind Studio');
    await label(page, 'Contact name').fill('Asha Raj');
    await label(page, 'Work email').fill('asha@example.test');
    await submit(page, 'Add customer');
    await visible(heading(page, 'Northwind Studio'));

    await action(page, 'Leads').click();
    await action(page, 'Add lead').click();
    await label(page, 'Lead title').fill('Workflow portal');
    await label(page, 'Deal value (INR)').fill('125000.50');
    await label(page, 'Assign to').selectOption({ label: 'Sales Colleague' });
    await label(page, 'Customer').selectOption({ label: 'Northwind Studio' });
    await submit(page, 'Add lead');
    await visible(heading(page, 'Workflow portal'));
    await action(page, 'Overview').click();
    await page.getByRole('button', { name: /No follow-up booked/ }).click();
    assert.equal(await label(page, 'Filter by action category').inputValue(), 'missing_followup');
    await action(page, 'Workflow portal').click();
    await visible(heading(page, 'Workflow portal'));
    await action(sales, 'Leads').click();
    await action(sales, 'Workflow portal').click();
    await visible(heading(sales, 'Workflow portal'));

    await action(sales, 'Schedule follow-up').click();
    await label(sales, 'Follow-up title').fill('Confirm scope');
    await submit(sales, 'Schedule follow-up');
    await visible(action(sales, 'Confirm scope'));
    await action(sales, 'Reschedule follow-up').click();
    await label(sales, 'New due date and time').fill('2099-11-30T14:00');
    await submit(sales, 'Save new due date');
    await visible(sales.getByText('Follow-up rescheduled', { exact: true }));
    await action(sales, 'Complete follow-up').click();
    await label(sales, 'Outcome (optional)').fill('Scope confirmed by customer.');
    await submit(sales, 'Mark complete');
    await visible(sales.getByText('Follow-up completed', { exact: true }));

    await action(page, 'Edit lead').click();
    await label(page, 'Status').selectOption('Won');
    await submit(page, 'Save changes');
    await action(page, 'Overview').click();
    await page.getByRole('button', { name: /Ready for handoff/ }).click();
    assert.equal(await label(page, 'Filter by action category').inputValue(), 'ready_for_handoff');
    await action(page, 'Workflow portal').click();
    await action(page, 'Create project').click();
    await label(page, 'Project brief').fill('Deliver a workflow portal and train the support team.');
    await submit(page, 'Create project');
    await visible(heading(page, 'Customer handoff'));
    await visible(page.getByText('asha@example.test', { exact: true }));
    await action(page, 'Share summary').click();
    const handoff = label(page, 'Handoff text');
    assert.match(await handoff.inputValue(), /Company: Northwind Studio\nContact: Asha Raj/);
    assert.match(await handoff.inputValue(), /Deliver a workflow portal and train the support team\./);
    await action(page, 'Copy summary').click();
    await visible(page.getByRole('button', { name: /Copied|Press Ctrl\+C to copy/ }));
    await action(page, 'Close').click();
    const projectUrl = page.url();

    await action(page, 'Switch or create workspace').click();
    await action(page, 'Create workspace').click();
    await label(page, 'Company name').fill('Second Company');
    await submit(page, 'Create workspace');
    await visible(heading(page, 'Welcome back, Owner'));
    await page.goto(projectUrl);
    await visible(page.getByText('Project not found in this workspace.', { exact: true }));
    await action(page, 'Sign out').click();
    await visible(heading(page, 'Sign in'));
    await sales.context().close();
    await page.context().close();
}

async function departments(browser, errors) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(url);
    await action(page, 'Open demo workspace').click();
    await visible(heading(page, 'Welcome back, Alex'));
    for (const [nav, section] of [
        ['Sales orders', 'Sales order register'], ['Project planning', 'Projects'],
        ['HR & People', 'Recruitment pipeline'], ['Inventory', 'Stock balances'],
        ['Workflows', 'Workflow rules'], ['Communication', 'Workspace chat channels'],
        ['Analytics', 'Sales forecast'], ['Documents', 'Document library'],
        ['IT management', 'Support tickets'], ['Notifications', 'Recent notifications'],
    ]) {
        await page.locator('.side-nav').getByRole('button', { name: nav, exact: true }).click();
        await visible(heading(page, section));
    }
    await action(page, 'Project planning').click();
    await action(page, 'Open plan').click();
    await visible(heading(page, 'Project tasks'));
    await action(page, 'Add task').click();
    await label(page, 'Task name').fill('QA checklist');
    await submit(page, 'Save');
    await visible(page.getByText('QA checklist', { exact: true }));

    await action(page, 'HR & People').click();
    await action(page, 'Add candidate').click();
    await label(page, 'Full name').fill('Asha Nair');
    await label(page, 'Email').fill('asha@example.test');
    await label(page, 'Position').fill('Developer');
    await submit(page, 'Save');
    await visible(page.getByText('Asha Nair', { exact: true }));

    await action(page, 'Inventory').click();
    await action(page, 'Warehouses').click();
    await action(page, 'Add warehouse').click();
    await label(page, 'Warehouse name').fill('Simulation store');
    await label(page, 'Location').fill('Kottayam');
    await submit(page, 'Save');
    await visible(page.getByText('Simulation store', { exact: true }));

    await action(page, 'Communication').click();
    await action(page, 'Open chat').click();
    await action(page, 'Write message').click();
    await label(page, 'Message').fill('Project checkpoint complete.');
    await submit(page, 'Save');
    await visible(page.getByText('Project checkpoint complete.', { exact: true }));

    await action(page, 'Documents').click();
    await action(page, 'Upload document').click();
    await label(page, 'Document title').fill('QA notes');
    await label(page, 'File').setInputFiles({ name: 'qa.txt', mimeType: 'text/plain', buffer: Buffer.from('Release tested') });
    await submit(page, 'Upload');
    await action(page, 'Open document').click();
    await visible(page.getByText('qa.txt', { exact: true }));
    await visible(page.getByRole('link', { name: 'Download', exact: true }));

    await action(page, 'Business assistant').click();
    await action(page, 'Ask a question').click();
    await label(page, 'Question or command').fill('Show overdue tasks');
    await submit(page, 'Ask');
    await visible(page.getByText(/Overdue tasks: 1/));
    await action(page, 'Ask a question').click();
    await label(page, 'Question or command').fill('Open projects');
    await submit(page, 'Ask');
    await visible(heading(page, 'Project planning'));
    await page.context().close();
}

async function main() {
    const root = await mkdtemp(path.join(tmpdir(), 'opstwin-browser-'));
    const server = spawn(process.env.OPSTWIN_TEST_PYTHON || 'python', ['run.py', '--demo', '--port', '8175'], {
        cwd: path.resolve(__dirname, '..'),
        env: { ...process.env, OPSTWIN_DATABASE_URL: path.join(root, 'browser.db'), OPSTWIN_ORIGIN: url, OPSTWIN_SECURE_COOKIE: '0' },
        stdio: ['ignore', 'ignore', 'inherit'],
    });
    let browser;
    try {
        await waitForServer(server);
        const executablePath = process.env.OPSTWIN_CHROMIUM_PATH;
        browser = await chromium.launch(executablePath ? {
            executablePath,
            ignoreDefaultArgs: ['--enable-unsafe-swiftshader'],
            args: ['--disable-gpu', '--disable-software-rasterizer', '--use-gl=disabled', '--no-zygote'],
        } : {});
        const errors = [];
        await sampleWorkspace(browser, errors);
        await userWorkflow(browser, errors);
        await departments(browser, errors);
        assert.deepEqual(errors, []);
        console.log('PASS: Desktop and mobile navigation, onboarding, role scope, action queue, follow-up rescheduling, handoff summary, workspace isolation, and the new department workflows.');
    } finally {
        if (browser) await browser.close();
        if (server.exitCode == null) {
            server.kill();
            await new Promise(resolve => server.once('exit', resolve));
        }
        await rm(root, { recursive: true, force: true });
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
