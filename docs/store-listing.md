# Store listing

The text and answers to paste into the Chrome Web Store dashboard (#111), in English and
Romanian. Images: [`docs/store/`](store/) (made with [`qa/store`](../qa/store/README.md)).
Privacy policy: [`docs/privacy-policy.md`](privacy-policy.md).

## Store listing tab

| Field | Value |
|---|---|
| Name | ConstantaE (from the manifest) |
| Summary | The manifest's `extensionDescription`, max. 132 characters (checked by a test) |
| Category | Shopping |
| Language | Romanian (default), English |
| Screenshots | `docs/store/<lang>-1-images.png`, `-2-seller.png`, `-3-legal.png` (1280×800) |
| Small promo tile | `docs/store/<lang>-promo-440x280.png` |
| Icon | `extension/public/icon/128.png` (already in the zip) |
| Homepage URL | https://github.com/Alex-Bancila/ConstantaE |
| Support URL | https://github.com/Alex-Bancila/ConstantaE/issues |

### Description (English)

```text
Shopping online and not sure about a listing? Open ConstantaE on the product page and it checks three things for you:

• Photos: estimates how likely each product photo is to be AI-generated, and marks the photos on the page.
• Seller: checks whether the seller shows what Romanian law requires: company registration number (CUI), ANPC and SOL links, a return policy, and a secure connection. It also looks the CUI up in ANAF's public register.
• Your rights: a short summary of your rights as a buyer for this offer, with links to the articles of Romanian consumer law it relies on (OUG 34/2014, OG 21/1992).

It reads a page only when you ask it to. No account needed, no ads, no tracking.

The results are estimates to help you decide; they are not legal advice.

Made by a student team at Babeș-Bolyai University, Cluj-Napoca.
```

### Descriere (română)

```text
Cumperi online și nu ești sigur de un anunț? Deschide ConstantaE pe pagina produsului și verifică pentru tine trei lucruri:

• Pozele: estimează cât de probabil este ca fiecare poză să fie generată cu IA și le marchează pe pagină.
• Vânzătorul: verifică dacă vânzătorul afișează ce cere legea: CUI, linkurile ANPC și SOL, politica de retur și o conexiune securizată. Caută și CUI-ul în registrul public ANAF.
• Drepturile tale: un rezumat scurt al drepturilor tale ca și cumpărător pentru această ofertă, cu linkuri către articolele din legislația consumatorului pe care se bazează (OUG 34/2014, OG 21/1992).

Citește o pagină doar când îi ceri. Nu ai nevoie de cont, fără reclame, fără urmărire.

Rezultatele sunt estimări care te ajută să decizi; nu sunt consultanță juridică.

Făcut de o echipă de studenți de la Universitatea Babeș-Bolyai, Cluj-Napoca.
```

## Privacy practices tab

**Single purpose**

> ConstantaE helps a shopper check the product page they are on before buying: whether the
> product photos look AI-generated, whether the seller shows the information Romanian
> consumer law requires, and what the buyer's rights are.

**Permission justifications**

| Permission | Justification |
|---|---|
| `activeTab` | Reads the product page the user is on, only after they open the extension on that tab. |
| `scripting` | Injects the script that reads the product details and marks the photos, into the current tab only, when the user asks for an analysis. |
| `storage` | Keeps the user signed in (stores the session token locally). |
| Host permission (the backend's address) | Sends the product details to our backend and receives the analysis. No other sites. |

**Remote code:** No. All code is in the package; the backend returns only JSON data.

**Data usage.** Tick:

- **Website content**: product title, price, image addresses, seller details and legal
  links of the page the user chooses to analyse, and the text of up to two of the shop's
  own return-policy / terms pages linked from it.
- **Web history**: the address and title of that page, which the backend stores with the
  analysis (privacy policy, section 5).
- **Personally identifiable information**: the email address of an account (accounts are
  optional).
- **Authentication information**: the password, sent only to sign up or sign in and stored
  only as a hash, and the session token.

Certify all three: not sold to third parties; not used or transferred for purposes
unrelated to the item's single purpose; not used to determine creditworthiness or for lending.

**Privacy policy URL:** https://github.com/Alex-Bancila/ConstantaE/blob/main/docs/privacy-policy.md

## Firefox (addons.mozilla.org)

The release also builds a Firefox zip. Before submitting it to AMO:

- add an add-on ID (`browser_specific_settings.gecko.id`) to the manifest in `wxt.config.ts`;
- check AMO's current requirements for declaring data collection in the manifest;
- note that hiding the session token from content scripts (`setAccessLevel`) is
  Chrome-only, so on Firefox the token is protected only by the content script never
  reading it.
