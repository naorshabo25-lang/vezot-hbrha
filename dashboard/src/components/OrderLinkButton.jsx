import { useState } from 'react';

const API = (window.location.port === '5173' || window.location.port === '5174') ? `http://${window.location.hostname}:8000` : '';

const btn = {
  display: 'inline-flex', alignItems: 'center', gap: 6, padding: '7px 14px', borderRadius: 9,
  fontSize: 12, fontWeight: 700, cursor: 'pointer', whiteSpace: 'nowrap', textDecoration: 'none',
  background: '#fff7ed', color: '#c2410c', border: '1px solid #fed7aa',
};

// קישור הזמנה אישי וקבוע ללקוח
export default function OrderLinkButton({ customerId }) {
  const [link, setLink] = useState(null);
  const [status, setStatus] = useState('');

  const open = async () => {
    setStatus('loading');
    try {
      const r = await fetch(`${API}/api/customers/${customerId}/order-link`, { method: 'POST' });
      if (!r.ok) throw new Error();
      setLink(await r.json());
      setStatus('');
    } catch {
      setStatus('error');
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link.url);
      setStatus('copied');
      setTimeout(() => setStatus(''), 2000);
    } catch {
      window.prompt('העתק את הקישור:', link.url);
    }
  };

  if (!link) return (
    <button onClick={open} disabled={status === 'loading'} style={btn}>
      {status === 'error' ? '⚠ שגיאה, נסה שוב' : status === 'loading' ? '⏳...' : '🔗 קישור להזמנה'}
    </button>
  );

  return (
    <>
      <button onClick={copy} title={link.url} style={btn}>{status === 'copied' ? '✓ הועתק' : '📋 העתק קישור'}</button>
      <a href={`https://wa.me/?text=${encodeURIComponent(link.text)}`} target="_blank" rel="noreferrer"
        style={{ ...btn, background: '#16a34a', color: '#fff', border: '1px solid #16a34a' }}>
        💬 שלח קישור בוואטסאפ
      </a>
    </>
  );
}
