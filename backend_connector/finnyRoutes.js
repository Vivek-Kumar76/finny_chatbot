// Add this to your LOCAL Node/Express + MongoDB backend.
//   app.use('/api/finny', finnyRoutes({ db, requireAuth, saveTransaction }));
//
// db              MongoDB database (with Mongoose: mongoose.connection.db)
// requireAuth     your existing login middleware. It must set req.userId
// saveTransaction your existing function: async (userId, transaction) => savedTransaction
//
// .env of the local backend: CHATBOT_URL=https://....run.app  and  CHATBOT_API_KEY=same key as on GCP
import express from 'express';
import { ObjectId } from 'mongodb';

// Change field names here if your collections use different ones
const money = (v) => Number(v?.toString() ?? 0); // also handles Decimal128
const map = {
  transactions: (t) => ({ type: t.type, amount: money(t.amount), category: t.category || 'Other', description: t.description || '', date: t.date }),
  budgets: (b) => ({ category: b.category, limit: money(b.limit), month: b.month || null }),
  goals: (g) => ({ name: g.name, target: money(g.target), saved: money(g.saved), target_date: g.targetDate || null }),
  bills: (b) => ({ name: b.name, amount: money(b.amount), due_date: b.dueDate }),
  accounts: (a) => ({ name: a.name, balance: money(a.balance) }),
};

async function loadUser(db, userId) {
  // If your collections store userId as a plain string, use: const mine = { userId: String(userId) };
  const mine = { userId: new ObjectId(String(userId)) };
  const since = new Date(); since.setMonth(since.getMonth() - 12);
  const get = async (name, filter = {}, sort = { _id: -1 }, limit = 200) =>
    (await db.collection(name).find({ ...mine, ...filter }).sort(sort).limit(limit).toArray()).map(map[name]);
  const [transactions, budgets, goals, bills, accounts, user] = await Promise.all([
    get('transactions', { date: { $gte: since } }, { date: -1 }, 5000),
    get('budgets'), get('goals', {}, { _id: -1 }, 100), get('bills'), get('accounts', {}, { _id: -1 }, 50),
    db.collection('users').findOne({ _id: mine.userId }, { projection: { name: 1, language: 1 } }),
  ]);
  return { profile: { name: (user?.name || '').slice(0, 60), language: user?.language || 'english' }, data: { transactions, budgets, goals, bills, accounts } };
}

async function callFinny(path, body) {
  const r = await fetch(process.env.CHATBOT_URL.replace(/\/$/, '') + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-API-Key': process.env.CHATBOT_API_KEY },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(60_000),
  });
  if (!r.ok) throw new Error(`Finny returned ${r.status}: ${(await r.text()).slice(0, 300)}`);
  return r.json();
}

export function finnyRoutes({ db, requireAuth, saveTransaction }) {
  const router = express.Router();
  const safe = (fn) => async (req, res) => {
    try { await fn(req, res); } catch (e) { console.error(e.message); res.status(502).json({ error: 'Finny is not available right now.' }); }
  };
  router.use(express.json({ limit: '20kb' }), requireAuth);

  // Browser sends { message, context }. The user ID comes from the login only.
  router.post('/chat', safe(async (req, res) => {
    const message = typeof req.body?.message === 'string' ? req.body.message.trim() : '';
    if (!message || message.length > 500) return res.status(400).json({ error: 'Write a message of up to 500 characters.' });
    res.json(await callFinny('/chat', { message, context: req.body.context ?? null, ...(await loadUser(db, req.userId)) }));
  }));

  router.get('/insights', safe(async (req, res) => res.json(await callFinny('/insights', await loadUser(db, req.userId)))));

  // Call this only after the user presses "Yes". Values are checked again because they come from the browser.
  router.post('/confirm', safe(async (req, res) => {
    const t = req.body?.transaction ?? {};
    const amount = Number(t.amount);
    const date = new Date(`${t.date}T00:00:00+05:30`);
    if (!['income', 'expense'].includes(t.type) || !(amount > 0 && amount <= 1e10) || !/^\d{4}-\d\d-\d\d$/.test(t.date) || Number.isNaN(date.getTime()))
      return res.status(400).json({ error: 'The transaction is not valid.' });
    res.json({ saved: await saveTransaction(req.userId, {
      type: t.type, amount, date, category: String(t.category || 'Other').slice(0, 200), description: String(t.description || '').slice(0, 200) }) });
  }));
  return router;
}
