# ConstantaE privacy policy

> **Draft (#111).** Before publishing, fill in the `[TO FILL]` contact email. Keep it in
> sync with the code: it describes what the extension and backend actually do.

[Română mai jos](#politica-de-confidențialitate-constantae)

**Last updated:** 16 December 2026

ConstantaE is a browser extension made by a student team at Babeș-Bolyai University,
Cluj-Napoca. It helps you check an online product listing: whether its photos look
AI-generated, whether the seller shows the information Romanian law requires, and what
your rights are as a buyer. This policy explains what data it uses and why.

## 1. In short

- The extension reads a page **only when you open it and ask for an analysis** on that tab.
- It sends our server the **product details** from that page (not your browsing history,
  cookies, or other tabs).
- We use them only to produce the analysis. We do not sell data, show ads, or use
  analytics or tracking.

## 2. What the extension reads in your browser

When you open the extension on a tab, it reads that page to find the product: title,
price and currency, product image addresses, the seller's name and company registration
number (CUI) if shown, and whether the page links to ANPC, SOL and a return policy. It
then marks the product photos on the page with their result. It does not read other tabs
and does not run on pages in the background.

To check the shop's terms, the extension also opens **up to two of the shop's own pages**
linked from the listing (its return policy and terms), on the same site, without sending
your cookies, and reads their text.

The extension stores only one thing in your browser: if you sign in, your **session
token**, so that you stay signed in. Signing out deletes it.

## 3. What is sent to our server

When you ask for an analysis, the extension sends our server:

- the page address (URL) and the site's name,
- the product title, price, currency and image addresses,
- the seller's name, CUI and seller type, if found,
- whether the page links to ANPC, SOL and a return policy,
- the text of the shop's return policy and terms, if found (at most 20,000 characters),
- the extension's language (Romanian or English), for the wording of the results.

Like any website, our server also sees your IP address with each request.

## 4. What our server does with it, and who else is involved

To produce the analysis, the server:

- **downloads the product photos** from the shop's own servers and checks them with an
  image model running on our server. The shop sees a request from our server, not from you;
- **looks up the CUI** in the public register of ANAF (the Romanian tax authority);
- **on second-hand marketplaces** (OLX, Vinted, LaJumate, Okazii, Publi24), keeps a short
  **fingerprint** of each product photo: two 64-bit numbers computed from the photo, which
  cannot be turned back into it. It stores them with the listing's address (without
  tracking parameters) and a one-way keyed code derived from the seller's company ID or
  name, never the name itself. They are used only to warn when the same photo appears in
  another seller's listing, a common sign of a scam;
- **asks Anthropic's Claude API** to: write the summary of your rights (it sends the seller
  type, the seller checks that failed, which can include the seller's company name and CUI,
  and the text of the relevant laws); check the shop's terms against the law (it sends the
  terms text from section 3 and the relevant articles); and, if enabled, check whether up to
  three product photos show the product in the title (it sends those photos and the title).
  Nothing about you is sent. Anthropic is in the United States.

Our server runs on Microsoft Azure, in its Austria East region (Vienna, Austria, in the EU).

## 5. How long we keep data

| Data | Where | Kept for |
|---|---|---|
| Analysis results, while you wait for them | server cache | 24 hours |
| Result for each product photo, by its address | server cache | 7 days |
| ANAF lookups, by CUI | server cache | 24 hours |
| Result of the photo-and-title check, by photo | server cache | 7 days |
| Photo fingerprints, listing address and seller code (second-hand marketplaces only) | server database | 90 days |
| A copy of each finished analysis: page address, title and results | server database | until deleted |
| Database backups | server | 7 days |
| Server logs (requests, page addresses, IP addresses) | server | overwritten automatically, limited in size |

The stored analyses and photo fingerprints are not linked to you: there is no account or
identifier attached to them.

**Accounts.** Accounts are optional; analysing never needs one. An account stores your
email address, your password (only as a secure hash, never the password itself), your
sign-in sessions and the pages you choose to save (page address, title, site and the
analysis result).

| Account data | Kept for |
|---|---|
| Email address and password hash | until you delete your account |
| Sign-in sessions | 30 days after last use; expired ones are removed daily; signing out removes one at once |
| Saved pages | until you remove them or delete your account |

From the extension's settings page you can **download all your account data** (as a JSON
file) and **delete your account**, which removes your sessions and saved pages with it.

## 6. Your rights

Under the GDPR you can ask what data we hold about you, have it corrected or deleted,
object to its use, and complain to the Romanian data protection authority (ANSPDCP,
www.dataprotection.ro). You can export or delete your account data yourself from the
extension's settings page. Because analyses that are not saved to an account are not
linked to people, we can usually find one only by its page address. Write to us at
**[TO FILL: contact email]**.

## 7. Changes

If this policy changes, we update it here and change the date at the top.

---

# Politica de confidențialitate ConstantaE

**Ultima actualizare:** 16 decembrie 2026

ConstantaE este o extensie de browser făcută de o echipă de studenți de la Universitatea
Babeș-Bolyai din Cluj-Napoca. Te ajută să verifici un anunț de produs online: dacă pozele
par generate cu AI, dacă vânzătorul afișează informațiile cerute de lege și ce drepturi
ai ca și cumpărător. Această politică explică ce date folosește și de ce.

## 1. Pe scurt

- Extensia citește o pagină **doar când o deschizi și ceri o analiză** pe acel tab.
- Trimite serverului nostru **detaliile produsului** de pe acea pagină (nu istoricul tău,
  cookie-uri sau alte taburi).
- Le folosim doar pentru analiză. Nu vindem date, nu afișăm reclame și nu folosim
  analytics sau urmărire.

## 2. Ce citește extensia în browserul tău

Când deschizi extensia pe un tab, ea citește pagina ca să găsească produsul: titlul,
prețul și moneda, adresele pozelor, numele vânzătorului și CUI-ul dacă apar, și dacă
pagina are link către ANPC, SOL și politica de retur. Apoi marchează pozele produsului
pe pagină cu rezultatul lor. Nu citește alte taburi și nu rulează în fundal.

Ca să verifice termenii magazinului, extensia deschide și **cel mult două pagini ale
magazinului** legate din anunț (politica de retur și termenii), de pe același site, fără
să trimită cookie-urile tale, și le citește textul.

Extensia păstrează în browser un singur lucru: dacă te conectezi, **tokenul de sesiune**,
ca să rămâi conectat. Deconectarea îl șterge.

## 3. Ce se trimite serverului nostru

Când ceri o analiză, extensia trimite serverului:

- adresa paginii (URL) și numele site-ului,
- titlul, prețul, moneda și adresele pozelor produsului,
- numele vânzătorului, CUI-ul și tipul vânzătorului, dacă au fost găsite,
- dacă pagina are link către ANPC, SOL și politica de retur,
- textul politicii de retur și al termenilor magazinului, dacă au fost găsite (cel mult 20.000 de caractere),
- limba extensiei (română sau engleză), pentru textul rezultatelor.

Ca orice site, serverul vede și adresa ta IP la fiecare cerere.

## 4. Ce face serverul cu ele și cine mai e implicat

Pentru analiză, serverul:

- **descarcă pozele produsului** de pe serverele magazinului și le verifică cu un model
  care rulează pe serverul nostru. Magazinul vede o cerere de la serverul nostru, nu de la tine;
- **caută CUI-ul** în registrul public al ANAF;
- **pe platformele de anunțuri second-hand** (OLX, Vinted, LaJumate, Okazii, Publi24),
  păstrează o scurtă **amprentă** a fiecărei poze de produs: două numere de 64 de biți
  calculate din poză, din care poza nu poate fi refăcută. Le păstrează împreună cu adresa
  anunțului (fără parametrii de urmărire) și un cod unidirecțional cu cheie, obținut din
  CUI-ul sau numele vânzătorului, niciodată numele în sine. Le folosește doar ca să te
  avertizeze când aceeași poză apare în anunțul altui vânzător, un semn frecvent de țeapă;
- **cere API-ului Claude de la Anthropic**: să scrie rezumatul drepturilor tale (trimite
  tipul vânzătorului, verificările vânzătorului care au eșuat, care pot include numele
  firmei și CUI-ul, și textul legilor relevante); să verifice termenii magazinului față de
  lege (trimite textul termenilor din secțiunea 3 și articolele relevante); și, dacă este
  activată, să verifice dacă cel mult trei poze arată produsul din titlu (trimite pozele și
  titlul). Nu se trimite nimic despre tine. Anthropic se află în Statele Unite.

Serverul nostru rulează pe Microsoft Azure, în regiunea Austria East (Viena, Austria, în UE).

## 5. Cât timp păstrăm datele

| Date | Unde | Cât timp |
|---|---|---|
| Rezultatele analizei, cât timp aștepți | cache pe server | 24 de ore |
| Rezultatul fiecărei poze, după adresa ei | cache pe server | 7 zile |
| Căutările la ANAF, după CUI | cache pe server | 24 de ore |
| Rezultatul verificării pozei față de titlu, după poză | cache pe server | 7 zile |
| Amprentele pozelor, adresa anunțului și codul vânzătorului (doar platforme second-hand) | baza de date | 90 de zile |
| O copie a fiecărei analize terminate: adresa paginii, titlul și rezultatele | baza de date | până la ștergere |
| Copiile de siguranță ale bazei de date | server | 7 zile |
| Jurnalele serverului (cereri, adrese de pagini, adrese IP) | server | suprascrise automat, mărime limitată |

Analizele și amprentele pozelor păstrate nu sunt legate de tine: nu au atașat niciun cont
sau identificator.

**Conturi.** Contul este opțional; analiza nu are nevoie de el. Un cont păstrează adresa
ta de email, parola (doar ca hash securizat, niciodată parola în sine), sesiunile de
conectare și paginile pe care alegi să le salvezi (adresa paginii, titlul, site-ul și
rezultatul analizei).

| Datele contului | Cât timp |
|---|---|
| Adresa de email și hash-ul parolei | până îți ștergi contul |
| Sesiunile de conectare | 30 de zile de la ultima folosire; cele expirate se șterg zilnic; deconectarea o șterge imediat |
| Paginile salvate | până le ștergi sau îți ștergi contul |

Din pagina de setări a extensiei poți **descărca toate datele contului** (ca fișier JSON)
și îți poți **șterge contul**, odată cu sesiunile și paginile salvate.

## 6. Drepturile tale

Conform GDPR poți cere ce date avem despre tine, corectarea sau ștergerea lor, te poți
opune folosirii lor și poți depune plângere la ANSPDCP (www.dataprotection.ro). Datele
contului le poți descărca sau șterge singur din pagina de setări a extensiei. Pentru că
analizele care nu sunt salvate într-un cont nu sunt legate de persoane, de obicei putem
găsi una doar după adresa paginii. Scrie-ne la **[DE COMPLETAT: email de contact]**.

## 7. Modificări

Dacă politica se schimbă, o actualizăm aici și schimbăm data de sus.
