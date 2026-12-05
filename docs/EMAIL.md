# Sign-up, email verification and password reset

Everyone needs an account. New accounts give first name, last name, account type (Individual or Company,
with the company name), country, email and password. The app then emails a **6-digit code and a link**;
the account cannot sign in until one of them is used. "Forgot password?" on the sign-in page emails a
code and link to choose a new password.

## Who gets what

* Each sign-up gets **its own private workspace** (company name, or the person's name) and is its owner.
  Workspaces cannot see each other (PostgreSQL row-level security).
* The **first account ever created** is the installation administrator. Only it sees the Email card in
  API Configuration. On a fresh install the sign-up page first asks for the Gmail sender (step 1 of 2), so
  the administrator verifies their email with a code too.
* If this browser is already signed in, the sign-in and sign-up pages say so and offer **Sign out**.
* Accounts that existed before this feature are treated as already verified.
* To stop strangers creating accounts, set `ALLOW_REGISTRATION=false` in `.env`.

## Set up free email with Gmail (about 5 minutes)

Gmail lets you send about 500 emails a day for free through its SMTP server with an **App Password**.

1. Sign in to the Gmail account that should send the emails (a new one such as `yourfactory.noreply@gmail.com` is fine).
2. Open https://myaccount.google.com/signinoptions/twosv and turn on **2-Step Verification** (App Passwords need it).
3. Open https://myaccount.google.com/apppasswords, type a name such as `AI Factory`, click **Create**.
4. Google shows a 16-letter password like `abcd efgh ijkl mnop`. Copy it (you only see it once).
5. In the dashboard open **API Configuration**. In the **Email** card enter the Gmail address and the App
   Password, click **Save**, then **Send test email** and check that inbox (also Spam).

Alternatively put it in `.env` and restart:

```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USERNAME=yourfactory@gmail.com
SMTP_PASSWORD=abcdefghijklmnop
```

Other providers work too (Advanced in the Email card): any SMTP server, port 587 STARTTLS or 465 SSL.

## Security

* Codes and link tokens are stored only as hashes, are single-use, expire after 30 minutes
  (`EMAIL_CODE_MINUTES`), allow 5 wrong tries, and a new one cancels the old one.
* Sign-up, resend, sign-in, code entry and password-reset requests are rate-limited.
* Sign-up and "Forgot password?" answer the same way whether or not the email has an account, and emails
  are sent in the background, so nobody can use them to find out who has an account.
* Verification links are confirmed by the page (a button press in the browser), not by merely opening the
  URL, so email link scanners cannot use them up.
* Resetting or changing a password signs out every other browser.
* The App Password is encrypted in the database with `TOKEN_ENCRYPTION_KEY`.

## Troubleshooting

* **"Sign-up is not available yet because outgoing email has not been set up"**: finish the Gmail steps above.
* **Test email fails with "rejected the username or password"**: use the App Password, not your Gmail
  password, and make sure 2-Step Verification is on.
* **Code never arrives**: check Spam/Promotions; wait a minute; press "Resend code" (allowed every 45 s).
* **Emergency: verification must be skipped** (e.g. no internet): set `REQUIRE_EMAIL_VERIFICATION=false`.
