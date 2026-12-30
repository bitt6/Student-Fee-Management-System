# Learning Library — Cloudflare R2 setup

The Learning Library stores metadata in the Flask database and binary files in a **private Cloudflare R2 bucket**. Large uploads are sent directly from the admin's browser to R2 using a short-lived pre-signed PUT URL. The Railway service does not proxy the video bytes.

## Content structure

- Subjects: Math, Physical Science and Life Science
- Resource types: Lecture (MP4, WebM, MOV, M4V), PDF, Suggestion (PDF)
- Lecture limit: 1 GiB per file
- PDF / Suggestion limit: 100 MiB per file
- Students must be signed in to view a resource or request its short-lived download URL.
- Students can view published resources. Only admins can upload or delete resources.

## Create the bucket and API credentials

1. Sign in to the Cloudflare dashboard.
2. Open **R2 Object Storage** and create a bucket, for example `student-learning-library`.
3. Open **Manage R2 API Tokens** and create an S3 API token with **Object Read & Write** permission scoped only to this bucket.
4. Copy the Account ID, Access Key ID and Secret Access Key. The secret is shown only once; keep it private.
5. In Railway → Project → `web` → Variables, add these variables:

| Variable | Value |
|---|---|
| `R2_ACCOUNT_ID` | Cloudflare Account ID |
| `R2_ACCESS_KEY_ID` | R2 Access Key ID |
| `R2_SECRET_ACCESS_KEY` | R2 Secret Access Key |
| `R2_BUCKET_NAME` | Exact bucket name |

Never put these credentials in GitHub, a public message or a Student record.

## Configure bucket CORS

In the R2 bucket settings, add a CORS policy so the admin browser can upload directly. Restrict the origin to the production app domain:

```json
[
  {
    "AllowedOrigins": [
      "https://web-production-bd8bfb30.up.railway.app"
    ],
    "AllowedMethods": ["PUT", "GET", "HEAD"],
    "AllowedHeaders": ["*"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3600
  }
]
```

If you later add a custom website domain, add that exact HTTPS origin too. Do not use `*` for AllowedOrigins.

## Deploy and verify

1. Add the four variables in Railway and wait for the service to redeploy.
2. Open Admin Dashboard → **Learning Library**.
3. Confirm the orange “Cloud storage is not connected yet” warning is gone.
4. Upload a small test PDF first. Then upload a short video.
5. Sign in as a Student and confirm the resource appears under the correct subject and content type, opens, and downloads.
6. Delete the test item from Admin → Learning Library and confirm it disappears from the Student Library.

## Security and delivery notes

- The R2 bucket must remain private. Do not enable public bucket access for this application.
- Upload URLs expire after 15 minutes. A resource is saved to the database only after the server checks the object exists in R2.
- Student preview/download URLs expire after 15 minutes and are issued only after checking the Student session and published resource record.
- The R2 bucket API credentials are server-side Railway variables only.
- The current UI supports one shared library for all signed-in students. Class-wise or individual student targeting can be added later.
- For heavy lecture streaming, R2 supports object delivery without egress charges; request charges and storage beyond the free allowance may still apply. Check Cloudflare's current R2 pricing before growing usage.
