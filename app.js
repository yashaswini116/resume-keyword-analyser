/* ============================================================
   ResumeAI -- Frontend Logic (Python/Flask API edition)
   All heavy analysis runs through the Flask backend at
   http://localhost:5000/api/
   ============================================================ */
"use strict";

// ---------------------------------------------------------------------------
// Config
// ---------------------------------------------------------------------------
const API_BASE = "http://localhost:5000/api";

// ---------------------------------------------------------------------------
// DOM refs
// ---------------------------------------------------------------------------
const jobDescEl      = document.getElementById("jobDescription");
const resumeEl       = document.getElementById("resumeText");
const analyzeBtn     = document.getElementById("analyzeBtn");
const clearBtn       = document.getElementById("clearBtn");
const resultsPanel   = document.getElementById("resultsPanel");
const emptyState     = document.getElementById("emptyState");
const resultsContent = document.getElementById("resultsContent");
const jdCount        = document.getElementById("jdCount");
const resumeCount    = document.getElementById("resumeCount");
const jdFilename     = document.getElementById("jdFilename");
const resumeFilename = document.getElementById("resumeFilename");

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------
let lastResult = null;

// ---------------------------------------------------------------------------
// Char counters
// ---------------------------------------------------------------------------
function updateCount(textarea, countEl) {
  const len = textarea.value.length;
  countEl.textContent = len.toLocaleString() + " character" + (len !== 1 ? "s" : "");
}
jobDescEl.addEventListener("input", () => updateCount(jobDescEl, jdCount));
resumeEl.addEventListener("input",  () => updateCount(resumeEl,  resumeCount));

// ---------------------------------------------------------------------------
// Toast notifications
// ---------------------------------------------------------------------------
function showToast(msg, type = "error") {
  const existing = document.getElementById("resumeai-toast");
  if (existing) existing.remove();

  const toast = document.createElement("div");
  toast.id = "resumeai-toast";
  const isErr = type === "error";
  toast.style.cssText =
    "position:fixed;bottom:28px;right:28px;z-index:9999;" +
    "padding:14px 22px;border-radius:12px;font-size:.85rem;font-weight:600;" +
    "box-shadow:0 8px 32px rgba(0,0,0,.5);max-width:380px;line-height:1.5;" +
    "backdrop-filter:blur(12px);border:1px solid rgba(255,255,255,.1);" +
    "animation:fadeUp .3s ease both;" +
    (isErr
      ? "background:rgba(244,80,122,.15);color:#f4507a;"
      : "background:rgba(34,211,167,.12);color:#22d3a7;");
  toast.textContent = msg;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 5000);
}

// ---------------------------------------------------------------------------
// Button loading helpers
// ---------------------------------------------------------------------------
function setBtnLoading(btn, loading) {
  const textEl    = btn.querySelector(".btn-text");
  const spinnerEl = btn.querySelector(".btn-loading");
  btn.disabled    = loading;
  if (textEl)    textEl.style.display    = loading ? "none" : "";
  if (spinnerEl) spinnerEl.style.display = loading ? ""     : "none";
}

// ---------------------------------------------------------------------------
// Tab switching
// ---------------------------------------------------------------------------
function setupTabs() {
  document.querySelectorAll(".tab").forEach(tab => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
      document.querySelectorAll(".tab-content").forEach(c => (c.style.display = "none"));
      tab.classList.add("active");
      const pane = document.getElementById("tab-content-" + tab.dataset.tab);
      if (pane) pane.style.display = "block";
    });
  });
}
setupTabs();

// ---------------------------------------------------------------------------
// Keyword tag builder
// ---------------------------------------------------------------------------
function buildTags(keywords, type, containerId) {
  const container = document.getElementById(containerId);
  if (!container) return;
  container.innerHTML = "";
  if (!keywords || !keywords.length) {
    container.innerHTML =
      '<p style="color:var(--text-muted);font-size:.82rem">No ' + type + " keywords found.</p>";
    return;
  }
  keywords.forEach(kw => {
    const span = document.createElement("span");
    span.className = "kw-tag kw-" + type;
    span.textContent = kw;
    container.appendChild(span);
  });
}

// ---------------------------------------------------------------------------
// Category breakdown
// ---------------------------------------------------------------------------
function buildCategoryBreakdown(data) {
  const el = document.getElementById("categoryBreakdown");
  if (!el) return;
  el.innerHTML = "";
  if (!data || !data.length) {
    el.innerHTML = '<p style="color:var(--text-muted);font-size:.82rem">No categorised keywords found.</p>';
    return;
  }
  data.forEach(cat => {
    const row = document.createElement("div");
    row.className = "category-row";
    row.innerHTML =
      "<div class='category-header'>" +
        "<span class='category-name'>" + cat.name + "</span>" +
        "<span class='category-pct' style='color:" + cat.color + "'>" + cat.pct + "%</span>" +
      "</div>" +
      "<div class='category-bar'>" +
        "<div class='category-fill' style='width:0%;background:" + cat.color + "' data-pct='" + cat.pct + "'></div>" +
      "</div>";
    el.appendChild(row);
  });
  requestAnimationFrame(() => {
    document.querySelectorAll(".category-fill").forEach(bar => {
      bar.style.width = bar.dataset.pct + "%";
    });
  });
}

// ---------------------------------------------------------------------------
// Tips builder
// ---------------------------------------------------------------------------
function buildTips(tips) {
  const el = document.getElementById("tipsList");
  if (!el) return;
  el.innerHTML = "";
  (tips || []).forEach(tip => {
    const li = document.createElement("li");
    li.innerHTML = "<span class='tip-icon'>" + tip.icon + "</span><span>" + tip.text + "</span>";
    el.appendChild(li);
  });
}

// ---------------------------------------------------------------------------
// Highlighted resume
// ---------------------------------------------------------------------------
function buildHighlightedResume(resumeText, matched, partial) {
  const el = document.getElementById("highlightedResume");
  if (!el) return;

  // Escape HTML entities manually (avoid regex with & in PS)
  let html = resumeText
    .split("&").join("&amp;")
    .split("<").join("&lt;")
    .split(">").join("&gt;");

  const allKws = [
    ...(matched || []).map(k => ({ kw: k, cls: "hl-match"   })),
    ...(partial || []).map(k => ({ kw: k, cls: "hl-partial" })),
  ].sort((a, b) => b.kw.length - a.kw.length);

  allKws.forEach(({ kw, cls }) => {
    // Build a word-boundary regex without using & in the replacement string
    const escaped = kw.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const re = new RegExp("\\b(" + escaped + ")\\b", "gi");
    html = html.replace(re, "<mark class='" + cls + "'>$1</mark>");
  });
  el.innerHTML = html;
}

// ---------------------------------------------------------------------------
// Score card
// ---------------------------------------------------------------------------
function updateScoreCard(score, label) {
  const fill  = document.getElementById("scoreFill");
  const pct   = document.getElementById("scorePct");
  const badge = document.getElementById("scoreBadge");
  if (fill)  fill.style.width  = score + "%";
  if (pct)   pct.textContent   = score + "%";
  if (badge) {
    badge.textContent = label;
    badge.className   = "score-badge " + label.toLowerCase();
  }
}

function animateCounter(elId, target) {
  const el = document.getElementById(elId);
  if (!el) return;
  const start    = Date.now();
  const duration = 900;
  (function tick() {
    const p = Math.min((Date.now() - start) / duration, 1);
    const e = 1 - Math.pow(1 - p, 3);
    el.textContent = Math.round(e * target) + "%";
    if (p < 1) requestAnimationFrame(tick);
  })();
}

// ---------------------------------------------------------------------------
// Render all results
// ---------------------------------------------------------------------------
function renderResults(data, resumeText) {
  emptyState.style.display     = "none";
  resultsContent.style.display = "block";

  updateScoreCard(data.score, data.label);
  animateCounter("scorePct", data.score);

  buildTags(data.matched, "matched", "matchedList");
  buildTags(data.missing,  "missing",  "missingList");
  buildTags(data.partial,  "partial",  "partialList");

  const mc = document.getElementById("matchedCount");
  const ms = document.getElementById("missingCount");
  const mp = document.getElementById("partialCount");
  if (mc) mc.textContent = data.matched.length;
  if (ms) ms.textContent = data.missing.length;
  if (mp) mp.textContent = data.partial.length;

  buildCategoryBreakdown(data.category_breakdown);
  buildTips(data.tips);
  
  // --- AI Company Suggestions ---
  const resumeSkills = extractSkillsFromText(resumeText);
  const companyMatches = clientMatchCompanies(resumeSkills);
  
  // Persist for the dedicated /companies page
  try {
    sessionStorage.setItem("resumeai_companies", JSON.stringify(companyMatches));
  } catch(e) { console.warn("Failed to save matches to sessionStorage", e); }

  const aiSuggestions = generateAiSuggestions(resumeSkills, companyMatches, data.matched, data.missing, data.score);
  renderAiSuggestions(aiSuggestions);
  
  // Update the Company CTA card if it exists
  const companyMatchCount = document.getElementById("companyMatchCount");
  const companyCta = document.getElementById("companyCta");
  if (companyMatchCount && companyMatches.length > 0) {
    companyMatchCount.textContent = companyMatches.length;
    if (companyCta) companyCta.style.display = "block";
    renderCompanyPreview(companyMatches.slice(0, 3));
  }

  buildHighlightedResume(resumeText, data.matched, data.partial);

  const aiOut = document.getElementById("aiOutput");
  const aiErr = document.getElementById("aiError");
  if (aiOut) aiOut.style.display = "none";
  if (aiErr) aiErr.style.display = "none";

  setupTabs();
  resultsPanel.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ---------------------------------------------------------------------------
// AI Company Suggestions Logic
// ---------------------------------------------------------------------------

const KEYWORDS_FOR_EXTRACTION = [
  "python", "javascript", "typescript", "java", "c++", "c#", "ruby", "go", "rust", "php", "swift", "kotlin",
  "react", "vue", "angular", "node.js", "express", "django", "flask", "fastapi", "spring", "aws", "azure", "gcp",
  "docker", "kubernetes", "terraform", "sql", "mysql", "postgresql", "mongodb", "machine learning", "ai", "nlp"
];

function extractSkillsFromText(text) {
  const lower = text.toLowerCase();
  return KEYWORDS_FOR_EXTRACTION.filter(kw => lower.includes(kw));
}

const COMPANY_DB = {
  "Google":              { skills:["python","java","c++","go","javascript","typescript","machine learning","tensorflow","kubernetes","gcp","react","angular","sql"], industry:"Technology", icon:"🔍", color:"#4285F4", careers_url:"https://careers.google.com", description:"Global leader in search, advertising, and cloud computing. Known for high engineering standards and innovative AI research." },
  "Microsoft":           { skills:["c#","typescript","javascript","python","java","azure","docker","kubernetes","react","sql","machine learning"], industry:"Technology", icon:"🪟", color:"#00A4EF", careers_url:"https://careers.microsoft.com", description:"A technology giant providing software, cloud services, and hardware. Heavy focus on enterprise solutions and the Azure ecosystem." },
  "Amazon":              { skills:["python","java","javascript","typescript","aws","docker","kubernetes","terraform","dynamodb","react","node.js"], industry:"E-commerce / Cloud", icon:"📦", color:"#FF9900", careers_url:"https://www.amazon.jobs", description:"The world's largest e-commerce platform and cloud provider (AWS). values operational excellence and customer obsession." },
  "Meta":                { skills:["python","javascript","react","typescript","php","c++","machine learning","pytorch","graphql"], industry:"Social Media", icon:"🌐", color:"#0668E1", careers_url:"https://www.metacareers.com", description:"Leading social networking company focusing on the metaverse, AI, and connectivity across Facebook, Instagram, and WhatsApp." },
  "Apple":               { skills:["swift","python","c++","javascript","machine learning","react","sql","docker","kubernetes"], industry:"Consumer Electronics", icon:"🍎", color:"#A2AAAD", careers_url:"https://jobs.apple.com", description:"Pioneer in consumer electronics, software, and services. Known for design excellence and seamless integration of hardware and software." },
  "Netflix":             { skills:["python","java","javascript","react","node.js","aws","docker","kubernetes","microservices"], industry:"Entertainment", icon:"🎬", color:"#E50914", careers_url:"https://jobs.netflix.com", description:"The world's leading streaming entertainment service. Famous for its unique culture and high-scale distributed systems." },
  "Spotify":             { skills:["python","java","javascript","typescript","react","node.js","gcp","docker","kubernetes"], industry:"Music / Streaming", icon:"🎵", color:"#1DB954", careers_url:"https://www.lifeatspotify.com", description:"Leading audio streaming platform. Heavy focus on data-driven engineering and cross-functional agile 'squads'." },
  "Salesforce":          { skills:["java","javascript","python","react","typescript","sql","aws","docker","kubernetes"], industry:"Enterprise SaaS", icon:"☁️", color:"#00A1E0", careers_url:"https://www.salesforce.com/company/careers", description:"The world's #1 CRM platform. Focuses on cloud-based software for sales, service, marketing, and more." },
  "Uber":                { skills:["python","java","go","javascript","react","node.js","machine learning","sql","docker","kubernetes"], industry:"Transportation", icon:"🚗", color:"#000000", careers_url:"https://www.uber.com/careers", description:"Mobility and logistics platform. Solves complex real-time marketplace problems at massive scale using cutting-edge tech." },
  "Tesla":               { skills:["python","c++","java","machine learning","linux","docker","kubernetes","sql"], industry:"Automotive / Energy", icon:"⚡", color:"#CC0000", careers_url:"https://www.tesla.com/careers", description:"Accelerating the world's transition to sustainable energy. High focus on autonomy, robotics, and high-performance engineering." }
};

function clientMatchCompanies(resumeSkills) {
  const resumeSet = new Set(resumeSkills.map(s => s.toLowerCase()));
  const results = [];

  for (const company in COMPANY_DB) {
    const info = COMPANY_DB[company];
    const companySkills = info.skills.map(s => s.toLowerCase());
    const matchedSkills = companySkills.filter(s => resumeSet.has(s));
    
    if (matchedSkills.length > 0) {
      const matchPct = Math.round((matchedSkills.length / companySkills.length) * 100);
      results.push({
        company,
        match_pct: matchPct,
        matched_count: matchedSkills.length,
        total_skills: companySkills.length,
        matched_skills: matchedSkills,
        missing_skills: companySkills.filter(s => !resumeSet.has(s)),
        ...info
      });
    }
  }
  return results.sort((a, b) => b.match_pct - a.match_pct);
}

function generateAiSuggestions(resumeSkills, companyMatches, jdMatched, jdMissing, score) {
  const suggestions = [];

  // Profile Analysis
  suggestions.push({
    type: "profile",
    icon: "🧠",
    title: "Your Profile Analysis",
    text: `You have ${resumeSkills.length} core technical skills identified. Based on your background, you are a strong candidate for ${companyMatches.length > 0 ? companyMatches[0].industry : "Technology"} roles.`,
    color: "#7c5cfc"
  });

  // Best Match
  if (companyMatches.length > 0) {
    const best = companyMatches[0];
    suggestions.push({
      type: "best_match",
      icon: best.icon,
      title: `Top Career Match: ${best.company}`,
      text: `You match ${best.match_pct}% of ${best.company}'s typical requirements. Your skills in ${best.matched_skills.slice(0, 3).join(", ")} make you a standout applicant.`,
      color: best.color,
      url: best.url
    });
  }

  // Skill Gap for Top Company
  if (companyMatches.length > 0 && companyMatches[0].missing_skills.length > 0) {
    const best = companyMatches[0];
    suggestions.push({
      type: "skill_gap",
      icon: "🎯",
      title: `Skill Gap for ${best.company}`,
      text: `To reach a 100% match at ${best.company}, consider learning: ${best.missing_skills.slice(0, 3).join(", ")}.`,
      color: "#f4507a"
    });
  }

  // Quick Win
  if (jdMissing && jdMissing.length > 0) {
    suggestions.push({
      type: "quick_win",
      icon: "⚡",
      title: "Immediate ATS Boost",
      text: `Adding "${jdMissing[0]}" to your resume could increase your current score significantly for this specific application.`,
      color: "#f59e0b"
    });
  }

  return suggestions;
}

function renderAiSuggestions(suggestions) {
  const container = document.getElementById("aiSuggestionsContent");
  const card = document.getElementById("aiSuggestionsCard");
  if (!container || !card) return;

  if (!suggestions || suggestions.length === 0) {
    card.style.display = "none";
    return;
  }

  card.style.display = "block";
  container.innerHTML = "";

  suggestions.forEach((s, i) => {
    const item = document.createElement("div");
    item.className = "ai-suggestion-item";
    item.style.animationDelay = (i * 0.1) + "s";
    item.style.borderLeftColor = s.color;

    let linkHtml = "";
    if (s.url) {
      linkHtml = `<a href="${s.url}" target="_blank" class="ai-sug-link" style="color:${s.color}">View Openings →</a>`;
    }

    item.innerHTML = `
      <div class="ai-sug-header">
        <span class="ai-sug-icon" style="background:${s.color}15; border-color:${s.color}30">${s.icon}</span>
        <span class="ai-sug-title">${s.title}</span>
        <span class="ai-sug-type-badge" style="background:${s.color}15; color:${s.color}; border-color:${s.color}30">${s.type}</span>
      </div>
      <p class="ai-sug-text">${s.text}</p>
      ${linkHtml}
    `;
    container.appendChild(item);
  });
}

function renderCompanyPreview(matches) {
  const container = document.getElementById("companyPreview");
  if (!container) return;
  container.innerHTML = "";
  matches.forEach(m => {
    const pill = document.createElement("div");
    pill.className = "company-preview-pill";
    pill.innerHTML = `
      <span class="preview-icon" style="background:${m.color}15">${m.icon}</span>
      <span class="preview-name">${m.company}</span>
      <span class="preview-pct" style="color:${m.color}">${m.match_pct}%</span>
    `;
    container.appendChild(pill);
  });
}

// ---------------------------------------------------------------------------
// File upload helpers
// ---------------------------------------------------------------------------
function setupFileZone(zoneId, inputId, targetId, filenameEl) {
  const zone   = document.getElementById(zoneId);
  const input  = document.getElementById(inputId);
  const target = document.getElementById(targetId);
  if (!zone || !input || !target) return;

  const isJD = (targetId === "jobDescription");

  async function handleFile(file) {
    if (!file) return;
    const ext = file.name.split(".").pop().toLowerCase();

    if (ext === "txt") {
      target.value = await file.text();
      updateCount(target, isJD ? jdCount : resumeCount);
      filenameEl.textContent = "Loaded: " + file.name;
      return;
    }

    // PDF / DOCX -- send to Python backend
    zone.classList.add("parsing");
    filenameEl.textContent = "Parsing...";
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res  = await fetch(API_BASE + "/parse-file", { method: "POST", body: fd });
      const json = await res.json();
      if (!res.ok) throw new Error(json.error || "Parsing failed");
      target.value = json.text;
      updateCount(target, isJD ? jdCount : resumeCount);
      filenameEl.textContent = "Loaded: " + file.name;
    } catch (err) {
      filenameEl.textContent = "Error: " + err.message;
    } finally {
      zone.classList.remove("parsing");
    }
  }

  input.addEventListener("change", () => handleFile(input.files[0]));
  zone.addEventListener("dragover",  e => { e.preventDefault(); zone.classList.add("drag-over"); });
  zone.addEventListener("dragleave", ()  => zone.classList.remove("drag-over"));
  zone.addEventListener("drop", e => {
    e.preventDefault();
    zone.classList.remove("drag-over");
    handleFile(e.dataTransfer.files[0]);
  });
}

setupFileZone("jdUploadZone",     "jdFileInput",     "jobDescription", jdFilename);
setupFileZone("resumeUploadZone", "resumeFileInput", "resumeText",     resumeFilename);

// ---------------------------------------------------------------------------
// Analyze
// ---------------------------------------------------------------------------
analyzeBtn.addEventListener("click", async () => {
  const jd     = jobDescEl.value.trim();
  const resume = resumeEl.value.trim();

  if (!jd || !resume) {
    showToast("Please fill in both the Job Description and Resume fields.");
    return;
  }

  setBtnLoading(analyzeBtn, true);

  try {
    const res = await fetch(API_BASE + "/analyze", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({ jd, resume }),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error || "Server error " + res.status);
    }

    const data = await res.json();
    lastResult  = { ...data, jd, resume };
    renderResults(data, resume);

    // Save to history if logged in
    if (currentUser) {
      try {
        fetch(API_BASE + "/history", {
          method: "POST",
          headers: { 
            "Content-Type": "application/json",
            "Authorization": "Bearer " + currentUser.token
          },
          body: JSON.stringify({
            score: data.score,
            label: data.label,
            jd_preview: jd.substring(0, 200),
            matched_count: data.matched.length,
            missing_count: data.missing.length
          })
        });
      } catch (e) { console.warn("Failed to save history", e); }
    }

  } catch (err) {
    const msg = err.message || "";
    if (msg === "Failed to fetch" || msg.includes("NetworkError")) {
      showToast("Cannot connect to the Python backend. Make sure you ran: python app.py");
    } else {
      showToast("Error: " + msg);
    }
  } finally {
    setBtnLoading(analyzeBtn, false);
  }
});

// ---------------------------------------------------------------------------
// AI Enhance
// ---------------------------------------------------------------------------
async function handleAiEnhance() {
  if (!lastResult) return;
  const btn    = document.getElementById("aiEnhanceBtn");
  const outDiv = document.getElementById("aiOutput");
  const outTxt = document.getElementById("aiOutputText");
  const errDiv = document.getElementById("aiError");
  if (!btn) return;

  setBtnLoading(btn, true);
  if (outDiv) outDiv.style.display = "none";
  if (errDiv) errDiv.style.display = "none";

  try {
    const res = await fetch(API_BASE + "/enhance", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({
        resume:  lastResult.resume,
        missing: lastResult.missing,
        partial: lastResult.partial,
        jd:      lastResult.jd,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Enhancement failed");
    if (outTxt) outTxt.textContent = data.enhanced;
    if (outDiv) {
      outDiv.style.display = "block";
      outDiv.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
    if (data.message) showToast(data.message, "success");
  } catch (err) {
    if (errDiv) { errDiv.textContent = "Error: " + err.message; errDiv.style.display = "block"; }
  } finally {
    setBtnLoading(btn, false);
  }
}

// ---------------------------------------------------------------------------
// Copy AI output
// ---------------------------------------------------------------------------
function handleCopy() {
  const txt = document.getElementById("aiOutputText");
  if (!txt || !txt.textContent) return;
  navigator.clipboard.writeText(txt.textContent)
    .then(() => showToast("Copied to clipboard!", "success"))
    .catch(() => showToast("Copy failed - please select and copy manually."));
}

const aiEnhanceBtnEl = document.getElementById("aiEnhanceBtn");
const aiCopyBtnEl    = document.getElementById("aiCopyBtn");
if (aiEnhanceBtnEl) aiEnhanceBtnEl.addEventListener("click", handleAiEnhance);
if (aiCopyBtnEl)    aiCopyBtnEl.addEventListener("click",    handleCopy);

// ---------------------------------------------------------------------------
// Clear button
// ---------------------------------------------------------------------------
clearBtn.addEventListener("click", () => {
  jobDescEl.value = "";
  resumeEl.value  = "";
  updateCount(jobDescEl, jdCount);
  updateCount(resumeEl,  resumeCount);
  if (jdFilename)     jdFilename.textContent     = "";
  if (resumeFilename) resumeFilename.textContent = "";
  emptyState.style.display     = "flex";
  resultsContent.style.display = "none";
  lastResult = null;
});

// ---------------------------------------------------------------------------
// Authentication & User State
// ---------------------------------------------------------------------------
let currentUser = null;

function saveUserToLocal(userData) {
  if (userData) {
    localStorage.setItem("resumeai_user", JSON.stringify(userData));
    currentUser = userData;
  } else {
    localStorage.removeItem("resumeai_user");
    currentUser = null;
  }
}

function loadUserFromLocal() {
  const saved = localStorage.getItem("resumeai_user");
  if (saved) {
    try {
      currentUser = JSON.parse(saved);
      updateAuthUI();
    } catch (e) {
      localStorage.removeItem("resumeai_user");
    }
  }
}

function updateAuthUI() {
  const signInBtn    = document.getElementById("signInBtn");
  const userMenuWrap = document.getElementById("userMenuWrap");
  
  if (currentUser) {
    if (signInBtn)    signInBtn.style.display    = "none";
    if (userMenuWrap) userMenuWrap.style.display = "flex";
    
    // Update menu info
    const avatarEls = document.querySelectorAll("#userAvatar, #dropdownAvatar");
    const nameEls   = document.querySelectorAll("#userNameShort, #dropdownName");
    const emailEl   = document.getElementById("dropdownEmail");
    
    avatarEls.forEach(el => {
      el.textContent = currentUser.name.charAt(0).toUpperCase();
      el.style.background = currentUser.avatar_color || "#7c5cfc";
    });
    nameEls.forEach(el => el.textContent = currentUser.name);
    if (emailEl) emailEl.textContent = currentUser.email;
  } else {
    if (signInBtn)    signInBtn.style.display    = "flex";
    if (userMenuWrap) userMenuWrap.style.display = "none";
  }
}

window.openAuthModal = function(tab = 'login') {
  const overlay = document.getElementById("authOverlay");
  if (overlay) {
    overlay.classList.add("open");
    switchAuthTab(tab);
  }
};

window.closeAuthModal = function(e) {
  if (e && e.target !== e.currentTarget && !e.target.closest('.auth-close')) return;
  const overlay = document.getElementById("authOverlay");
  if (overlay) overlay.classList.remove("open");
};

window.switchAuthTab = function(target) {
  const loginForm    = document.getElementById("loginForm");
  const registerForm = document.getElementById("registerForm");
  const title        = document.getElementById("authTitle");
  const subtitle     = document.getElementById("authSubtitle");
  const indicator    = document.getElementById("authTabIndicator");
  const tabLogin     = document.getElementById("tabLogin");
  const tabRegister  = document.getElementById("tabRegister");

  if (target === "register") {
    if (loginForm) loginForm.style.display = "none";
    if (registerForm) registerForm.style.display = "flex";
    if (title) title.textContent = "Create account";
    if (subtitle) subtitle.textContent = "Join thousands of users landing more interviews.";
    if (indicator) indicator.classList.add("right");
    if (tabLogin) tabLogin.classList.remove("active");
    if (tabRegister) tabRegister.classList.add("active");
  } else {
    if (loginForm) loginForm.style.display = "flex";
    if (registerForm) registerForm.style.display = "none";
    if (title) title.textContent = "Welcome back";
    if (subtitle) subtitle.textContent = "Sign in to save your analysis history and personalize your experience.";
    if (indicator) indicator.classList.remove("right");
    if (tabLogin) tabLogin.classList.add("active");
    if (tabRegister) tabRegister.classList.remove("active");
  }
};

window.togglePasswordVisibility = function(btn) {
  const input = btn.parentElement.querySelector("input");
  if (input) {
    const isPass = input.type === "password";
    input.type = isPass ? "text" : "password";
    btn.innerHTML = isPass 
      ? `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>`
      : `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>`;
  }
};

window.handleLogin = async function(e) {
  e.preventDefault();
  const email    = document.getElementById("loginEmail").value;
  const password = document.getElementById("loginPassword").value;
  const errEl    = document.getElementById("loginError");
  const btn      = document.getElementById("loginSubmit");

  if (errEl) errEl.style.display = "none";
  setBtnLoading(btn, true);

  try {
    const res = await fetch(API_BASE + "/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Login failed");

    saveUserToLocal({ ...data.user, token: data.token });
    updateAuthUI();
    closeAuthModal();
    showToast(`Welcome back, ${data.user.name}!`, "success");
  } catch (err) {
    if (errEl) {
      errEl.textContent = err.message;
      errEl.style.display = "block";
    } else {
      showToast(err.message);
    }
  } finally {
    setBtnLoading(btn, false);
  }
};

window.handleRegister = async function(e) {
  e.preventDefault();
  const name     = document.getElementById("registerName").value;
  const email    = document.getElementById("registerEmail").value;
  const password = document.getElementById("registerPassword").value;
  const errEl    = document.getElementById("registerError");
  const btn      = document.getElementById("registerSubmit");

  if (errEl) errEl.style.display = "none";
  setBtnLoading(btn, true);

  try {
    const res = await fetch(API_BASE + "/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, email, password })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Registration failed");

    saveUserToLocal({ ...data.user, token: data.token });
    updateAuthUI();
    closeAuthModal();
    showToast(`Account created! Welcome, ${data.user.name}.`, "success");
  } catch (err) {
    if (errEl) {
      errEl.textContent = err.message;
      errEl.style.display = "block";
    } else {
      showToast(err.message);
    }
  } finally {
    setBtnLoading(btn, false);
  }
};

window.handleLogout = function() {
  saveUserToLocal(null);
  updateAuthUI();
  const menu = document.getElementById("userMenuWrap");
  if (menu) menu.classList.remove("open");
  showToast("You have been signed out.");
};

window.toggleUserMenu = function() {
  const menu = document.getElementById("userMenuWrap");
  if (menu) menu.classList.toggle("open");
};

// Close dropdown when clicking outside
document.addEventListener("click", (e) => {
  const menu = document.getElementById("userMenuWrap");
  if (menu && !menu.contains(e.target)) {
    menu.classList.remove("open");
  }
});

window.viewHistory = async function() {
  const overlay = document.getElementById("historyOverlay");
  const list    = document.getElementById("historyList");
  if (!overlay || !list) return;

  overlay.classList.add("open");
  const menu = document.getElementById("userMenuWrap");
  if (menu) menu.classList.remove("open");
  
  list.innerHTML = '<div class="history-loading"><span class="spinner"></span> Loading history...</div>';

  try {
    const res = await fetch(API_BASE + "/history", {
      headers: { "Authorization": "Bearer " + currentUser.token }
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error);

    if (!data.history || data.history.length === 0) {
      list.innerHTML = '<div class="history-empty">No analysis history yet.</div>';
      return;
    }

    list.innerHTML = "";
    data.history.forEach(item => {
      const div = document.createElement("div");
      div.className = "history-item";
      const date = new Date(item.created_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
      div.innerHTML = `
        <div class="history-score ${item.label.toLowerCase()}">${item.score}%</div>
        <div class="history-details">
          <div class="history-preview">${item.jd_preview}...</div>
          <div class="history-meta">
            <span>${date}</span> • <span>${item.matched_count} matched</span>
          </div>
        </div>
      `;
      list.appendChild(div);
    });
  } catch (err) {
    list.innerHTML = `<div class="history-error">Error: ${err.message}</div>`;
  }
};

window.closeHistoryModal = function(e) {
  if (e && e.target !== e.currentTarget && !e.target.closest('.auth-close')) return;
  const overlay = document.getElementById("historyOverlay");
  if (overlay) overlay.classList.remove("open");
};

// ---------------------------------------------------------------------------
// Server status check on load
// ---------------------------------------------------------------------------
(async function init() {
  loadUserFromLocal();
  try {
    const res  = await fetch(API_BASE + "/status", { signal: AbortSignal.timeout(3000) });
    const data = await res.json();
    if (data.status === "ok") {
      const footer = document.querySelector(".footer-text");
      if (footer) {
        const caps = data.capabilities;
        const badge = ok => (ok ? "[OK]" : "[off]");
        footer.innerHTML +=
          "<br><small style='opacity:.55;font-size:.7rem'>" +
          "Backend: Connected | " +
          "PDF: "  + badge(caps.pdf_parsing)  + " | " +
          "DOCX: " + badge(caps.docx_parsing) + " | " +
          "NLTK: " + badge(caps.nltk_nlp) +
          "</small>";
      }
    }
  } catch (_) {
    const banner = document.createElement("div");
    banner.id = "server-banner";
    banner.style.cssText =
      "position:fixed;top:0;left:0;right:0;z-index:9999;" +
      "background:rgba(244,80,122,.12);border-bottom:1px solid rgba(244,80,122,.3);" +
      "color:#f4507a;text-align:center;padding:10px 20px;font-size:.82rem;font-weight:600;" +
      "backdrop-filter:blur(8px);";
    banner.innerHTML =
      "Python backend not running -- start it with: " +
      "<code style='background:rgba(255,255,255,.1);padding:2px 8px;border-radius:4px'>python app.py</code>" +
      " <button onclick='this.parentNode.remove()' " +
      "style='margin-left:16px;opacity:.6;font-size:1.1rem;background:none;border:none;color:inherit;cursor:pointer'>x</button>";
    document.body.prepend(banner);
  }
})();
