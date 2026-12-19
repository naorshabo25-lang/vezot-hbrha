import { useState, useEffect } from 'react';

const API = (window.location.port === '5173' || window.location.port === '5174') ? `http://${window.location.hostname}:8000` : '';

const ZONE_STYLE = {
  'ירושלים צפון': { icon: '⬆️', color: '#2563eb', bg: '#eff6ff' },
  'ירושלים מערב': { icon: '⬅️', color: '#7c3aed', bg: '#f5f3ff' },
  'ירושלים דרום': { icon: '⬇️', color: '#d97706', bg: '#fffbeb' },
};

const input = {
  padding: '9px 12px', borderRadius: 8, border: '1px solid #e9ecef', fontSize: 13,
  background: '#fff', color: '#1e2d3d', outline: 'none', width: '100%', fontFamily: 'inherit',
};

// חלוקת ירושלים לאזורים: איזה נהג משרת כל אזור, ואילו שכונות שייכות לכל אזור
export default function ZonesCard() {
  const [data, setData] = useState(null);
  const [hoods, setHoods] = useState({});
  const [driverZones, setDriverZones] = useState({});
  const [status, setStatus] = useState('');
  const [test, setTest] = useState('');
  const [testResult, setTestResult] = useState(null);

  const apply = d => {
    setData(d);
    setHoods(Object.fromEntries(d.zones.map(z => [z, d.neighborhoods[z].join(', ')])));
    setDriverZones(Object.fromEntries(d.drivers.map(dr => [dr.id, dr.zones])));
  };

  useEffect(() => {
    fetch(`${API}/api/zones`).then(r => r.json()).then(apply).catch(() => setStatus('error'));
  }, []);

  const toggle = (driverId, zone) => setDriverZones(m => {
    const cur = m[driverId] || [];
    return { ...m, [driverId]: cur.includes(zone) ? cur.filter(z => z !== zone) : [...cur, zone] };
  });

  const save = async () => {
    setStatus('saving');
    try {
      const r = await fetch(`${API}/api/zones`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          neighborhoods: Object.fromEntries(data.zones.map(z => [z, (hoods[z] || '').split(/[,\n]/).map(s => s.trim()).filter(Boolean)])),
          drivers: driverZones,
        }),
      });
      if (!r.ok) throw new Error();
      apply(await r.json());
      setStatus('saved');
      setTimeout(() => setStatus(''), 2500);
    } catch {
      setStatus('error');
    }
  };

  const check = async () => {
    if (!test.trim()) return;
    const r = await fetch(`${API}/api/zones/check?address=${encodeURIComponent(test)}`);
    setTestResult(await r.json());
  };

  if (!data) return (
    <div style={{ color: status === 'error' ? '#dc2626' : '#9ca3af', fontSize: 13 }}>
      {status === 'error' ? 'לא הצלחתי לטעון את אזורי ירושלים' : 'טוען אזורים...'}
    </div>
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <p style={{ fontSize: 12, color: '#6b7280', margin: 0, lineHeight: 1.6 }}>
        הזמנה בירושלים משובצת לנהג של האזור לפי השכונה שבכתובת. כתובת בירושלים בלי שכונה מוכרת נשארת בלי נהג לשיבוץ ידני.
        כל עוד לא סימנת נהג לאף אזור, השיבוץ ממשיך כמו היום.
        {!data.active && <b style={{ color: '#b45309' }}> כרגע החלוקה עוד לא פעילה.</b>}
      </p>

      {data.zones.map(z => {
        const st = ZONE_STYLE[z] || {};
        return (
          <div key={z} style={{ border: `1px solid ${st.color}33`, background: st.bg, borderRadius: 12, padding: 14 }}>
            <div style={{ fontWeight: 800, color: st.color, fontSize: 14, marginBottom: 8 }}>{st.icon} {z}</div>
            <div style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', marginBottom: 6 }}>נהגים באזור</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 10 }}>
              {data.drivers.map(dr => {
                const on = (driverZones[dr.id] || []).includes(z);
                return (
                  <button key={dr.id} type="button" onClick={() => toggle(dr.id, z)} style={{
                    padding: '5px 12px', borderRadius: 16, fontSize: 12, fontWeight: 700, cursor: 'pointer',
                    border: `1px solid ${on ? st.color : '#e5e7eb'}`, background: on ? st.color : '#fff', color: on ? '#fff' : '#374151',
                  }}>{on ? '✓ ' : ''}{dr.name}</button>
                );
              })}
            </div>
            <div style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', marginBottom: 6 }}>שכונות ויישובים (מופרדים בפסיק)</div>
            <textarea style={{ ...input, minHeight: 64, resize: 'vertical' }} value={hoods[z] || ''}
              onChange={e => setHoods(h => ({ ...h, [z]: e.target.value }))} />
          </div>
        );
      })}

      <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
        <button onClick={save} disabled={status === 'saving'} style={{
          padding: '10px 28px', borderRadius: 10, fontSize: 13, fontWeight: 700, cursor: 'pointer', border: 'none',
          background: status === 'saved' ? '#16a34a' : '#1e2d3d', color: '#fff',
        }}>{status === 'saved' ? '✓ נשמר' : status === 'saving' ? 'שומר...' : 'שמור אזורים'}</button>
        {status === 'error' && <span style={{ color: '#dc2626', fontSize: 12, fontWeight: 700 }}>שגיאה בשמירה</span>}
      </div>

      <div>
        <div style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', marginBottom: 6 }}>בדיקת כתובת</div>
        <div style={{ display: 'flex', gap: 8 }}>
          <input style={input} value={test} placeholder="למשל: התנופה 7, תלפיות, ירושלים"
            onChange={e => { setTest(e.target.value); setTestResult(null); }} onKeyDown={e => e.key === 'Enter' && check()} />
          <button onClick={check} style={{ padding: '0 18px', borderRadius: 8, border: '1px solid #e5e7eb', background: '#fff', fontWeight: 700, cursor: 'pointer' }}>בדוק</button>
        </div>
        {testResult && (
          <div style={{ marginTop: 8, fontSize: 13, fontWeight: 600, color: testResult.zone ? '#166534' : '#b45309' }}>
            {testResult.zone
              ? `${testResult.zone}${testResult.driver_name ? ` → ${testResult.driver_name}` : ' (אין עדיין נהג לאזור)'}`
              : testResult.jerusalem ? 'ירושלים, אבל לא זוהתה שכונה — תשובץ ידנית' : 'לא בירושלים — השיבוץ לפי האזור הרגיל'}
          </div>
        )}
      </div>

      {data.unresolved.length > 0 && (
        <details>
          <summary style={{ cursor: 'pointer', fontSize: 12, fontWeight: 700, color: '#b45309' }}>
            ⚠️ {data.unresolved.length} לקוחות בירושלים שהכתובת שלהם לא שויכה לאזור
          </summary>
          <p style={{ fontSize: 11, color: '#6b7280', margin: '6px 0' }}>
            לתיקון: הוסף את השכונה לרשימה למעלה, או כתוב בשדה "אזור" של הלקוח "ירושלים צפון" / "ירושלים מערב" / "ירושלים דרום".
          </p>
          <div style={{ maxHeight: 220, overflowY: 'auto', fontSize: 12 }}>
            {data.unresolved.map(c => (
              <div key={c.id} style={{ padding: '5px 0', borderBottom: '1px solid #f3f4f6' }}>
                <b>{c.name}</b> <span style={{ color: '#9ca3af' }}>· {c.site_address || 'אין כתובת'} · {c.area || 'אין אזור'}</span>
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}
