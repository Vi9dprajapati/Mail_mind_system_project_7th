import re


def contains_any(text, keywords):
    """
    Case-insensitive whole-word/phrase matcher.
    Prevents accidental substring matches such as 'job' inside 'object'.
    """
    text = str(text or "").casefold()
    for keyword in keywords:
        keyword = str(keyword or "").strip().casefold()
        if not keyword:
            continue
        pattern = rf"(?<!\w){re.escape(keyword)}(?!\w)"
        if re.search(pattern, text, flags=re.UNICODE):
            return True
    return False


def contains_phrase(text, phrases):
    """Backward-compatible alias for phrase matching."""
    return contains_any(text, phrases)


def detect_priority(email):
    """
    Detect MailMind's independent Important and Urgent flags.
    Gmail labels and the legacy is_important field are deliberately ignored.
    """
    text = str(email.get("search_text") or "").casefold()
    subject = str(email.get("subject") or "").casefold()
    combined = f"{subject} {text}"

    important_words = [
        "action required", "action needed", "please respond",
        "response required", "reply required", "awaiting your response",
        "interview schedule", "interview invitation", "admit card",
        "hall ticket", "exam date", "exam result", "result declared",
        "document verification", "selection letter", "offer letter",
        "joining letter", "payment failed", "payment overdue",
        "account blocked", "account suspended", "security alert",
        "suspicious activity", "application rejected",
        "application approved", "application deadline",
        "verification required", "appointment confirmation",
        "fee payment deadline", "attendance shortage",
        "password changed", "new sign-in", "login attempt",
    ]
    urgent_words = [
        "urgent", "immediately", "immediate action",
        "as soon as possible", "asap", "expires today",
        "due today", "final reminder", "last chance",
        "within 24 hours", "critical alert", "emergency",
        "action required today", "respond by today",
        "deadline is today", "payment due today",
        "account will be suspended", "will be deleted today",
    ]

    important = contains_any(combined, important_words)
    urgent = contains_any(combined, urgent_words)
    if urgent:
        important = True
    return important, urgent


def classify_rules(email):
    text = str(email.get("search_text") or "").casefold()
    labels = email.get("gmail_labels") or []
    if isinstance(labels, str):
        labels = [labels]
    labels = [str(label).casefold() for label in labels]

    important, urgent = detect_priority(email)

    result = {
        "matched": False,
        "category": None,
        "subcategory": None,
        "confidence": 0.0,
        "is_important": important,
        "is_urgent": urgent,
        "reason": "No reliable rule matched.",
        "method": "rule",
    }

    def match(category, subcategory, confidence, reason):
        return {
            **result,
            "matched": True,
            "category": category,
            "subcategory": subcategory,
            "confidence": confidence,
            "reason": reason,
        }

    # 1. Security alerts
    if contains_any(text, [
        "suspicious login", "unusual sign-in",
        "unauthorized access", "security alert",
        "password reset", "password changed",
        "account recovery", "new device login",
        "two-factor authentication", "2-step verification",
        "account hacked", "account compromised",
    ]):
        if contains_any(text, ["otp", "one time password", "verification code"]):
            return match(
                "Security", "OTP Verification", 0.97,
                "Security-related verification code detected."
            )

        if contains_any(text, ["password reset", "forgot password"]):
            return match(
                "Security", "Password Reset", 0.97,
                "Password reset activity detected."
            )

        if contains_any(text, ["suspicious", "unauthorized", "hacked"]):
            return match(
                "Security", "Suspicious Activity", 0.98,
                "Suspicious or unauthorized account activity detected."
            )

        return match(
            "Security", "Security Alerts", 0.96,
            "Security alert detected in the email."
        )

    # 2. Competitive exams
    elif contains_any(text, [
        "upsc", "ssc cgl", "ssc chsl", "railway rrb",
        "ibps", "sbi po", "sbi clerk", "mppsc",
        "mpesb", "mp police", "nda exam", "cds exam",
        "afcat", "gate exam", "cat exam", "neet",
        "jee mains", "jee advanced", "cuet",
        "competitive examination", "government recruitment exam",
    ]):
        if contains_any(text, ["admit card", "hall ticket"]):
            return match(
                "Competitive Exams", "Admit Card", 0.99,
                "Competitive exam admit card information detected."
            )

        if contains_any(text, ["answer key", "provisional key"]):
            return match(
                "Competitive Exams", "Answer Key", 0.98,
                "Competitive exam answer key detected."
            )

        if contains_any(text, ["result declared", "exam result", "scorecard"]):
            return match(
                "Competitive Exams", "Exam Results", 0.98,
                "Competitive exam result information detected."
            )

        if contains_any(text, ["exam date", "exam schedule", "examination date"]):
            return match(
                "Competitive Exams", "Exam Date", 0.98,
                "Competitive exam date or schedule detected."
            )

        if contains_any(text, ["application fee", "fee payment"]):
            return match(
                "Competitive Exams", "Application Fee", 0.96,
                "Competitive exam application fee information detected."
            )

        if contains_any(text, ["application form", "apply online", "registration"]):
            return match(
                "Competitive Exams", "Application Forms", 0.95,
                "Competitive exam application information detected."
            )

        if contains_any(text, ["syllabus", "exam pattern"]):
            return match(
                "Competitive Exams", "Syllabus", 0.97,
                "Competitive exam syllabus information detected."
            )

        if contains_any(text, ["recruitment", "vacancy", "posts available"]):
            return match(
                "Competitive Exams", "Recruitment Notifications", 0.97,
                "Competitive exam recruitment notification detected."
            )

        return match(
            "Competitive Exams", "Exam Notifications", 0.92,
            "A recognized competitive exam was mentioned."
        )

    # 3. Career and interview
    elif contains_any(text, [
        "interview invitation", "interview schedule",
        "interview shortlisted", "technical interview",
        "hr interview", "interview round",
        "interview date", "interview link",
    ]):
        if contains_any(text, ["result", "selected", "not selected"]):
            return match(
                "Career & Jobs", "Interview Result", 0.98,
                "Interview result or selection information detected."
            )

        if "technical" in text:
            return match(
                "Career & Jobs", "Technical Interview", 0.98,
                "Technical interview information detected."
            )

        if "hr interview" in text:
            return match(
                "Career & Jobs", "HR Interview", 0.98,
                "HR interview information detected."
            )

        return match(
            "Career & Jobs", "Interview Schedule", 0.99,
            "Interview invitation or schedule detected."
        )

    elif contains_any(text, [
        "job offer", "offer letter", "employment offer",
    ]):
        return match(
            "Career & Jobs", "Offer Letter", 0.98,
            "Employment offer information detected."
        )

    elif contains_any(text, [
        "joining letter", "joining date", "onboarding",
    ]):
        return match(
            "Career & Jobs", "Joining Letter", 0.97,
            "Job joining or onboarding information detected."
        )

    elif contains_any(text, [
        "internship opportunity", "internship application",
        "internship offer", "internship program",
    ]):
        return match(
            "Career & Jobs", "Internship Opportunities", 0.96,
            "Internship-related information detected."
        )

    elif contains_any(text, [
        "job opening", "job vacancy", "career opportunity",
        "hiring", "walk-in drive",
    ]):
        return match(
            "Career & Jobs", "Job Opportunities", 0.95,
            "Job opportunity or hiring information detected."
        )

    # 4. Scholarships
    # The master tree contains Scholarships under both school and college.
    elif contains_any(text, [
        "scholarship", "scholarships", "scholarship application",
        "scholarship amount", "scholarship renewal",
        "scholarship portal", "national scholarship portal",
        "nsp scholarship", "post matric scholarship",
        "pre matric scholarship",
    ]):
        school_context = contains_any(text, [
            "school", "class 10", "class 12", "class x", "class xii",
            "school student", "school students", "school principal",
        ])
        college_context = contains_any(text, [
            "college", "university", "semester", "b.tech", "btech",
            "engineering student", "undergraduate", "postgraduate",
            "department", "hod", "institute", "student id",
        ])

        if school_context and not college_context:
            return match(
                "School & Students", "Scholarships", 0.96,
                "School-level scholarship information detected."
            )

        return match(
            "Education & College", "Scholarships", 0.96,
            "Higher-education or general scholarship information detected."
        )

    # 4. College and education
    elif contains_any(text, [
        "assignment submission", "submit your assignment",
        "assignment deadline", "lab assignment",
    ]):
        return match(
            "Education & College", "Assignments", 0.98,
            "College assignment instructions detected."
        )

    elif contains_any(text, [
        "mst exam", "mid semester", "internal examination",
        "semester examination", "university examination",
        "college exam timetable", "practical exam",
        "viva examination",
    ]):
        if contains_any(text, ["timetable", "schedule", "exam date"]):
            return match(
                "Education & College", "Exam Timetable", 0.98,
                "College examination timetable detected."
            )

        return match(
            "Education & College", "Internal Exams", 0.96,
            "College internal or semester examination detected."
        )

    elif contains_any(text, [
        "college notice", "hod notice", "department notice",
        "college circular", "faculty announcement",
    ]):
        if "hod" in text:
            return match(
                "Education & College", "HOD Notices", 0.97,
                "Notice from HOD or department context detected."
            )

        return match(
            "Education & College", "College Notices", 0.94,
            "College notice or circular detected."
        )

    elif contains_any(text, [
        "attendance shortage", "attendance report",
        "low attendance", "attendance alert",
    ]):
        return match(
            "Education & College", "Attendance Shortage", 0.97,
            "College attendance alert detected."
        )

    elif contains_any(text, [
        "college fee", "semester fee", "tuition fee",
        "fee receipt", "fee payment",
    ]):
        return match(
            "Education & College", "College Fees", 0.96,
            "College fee-related information detected."
        )

    # 5. Certificates and IEEE
    elif contains_any(text, [
        "ieee paper submission", "paper submission confirmation",
        "research paper submission", "conference paper",
    ]):
        return match(
            "Certificates & Achievements", "IEEE Paper Submission",
            0.98, "IEEE or research paper submission detected."
        )

    elif contains_any(text, [
        "certificate attached", "certificate issued",
        "download your certificate", "participation certificate",
        "completion certificate",
    ]):
        return match(
            "Certificates & Achievements", "Course Certificates",
            0.96, "Certificate issuance or delivery detected."
        )

    # 6. Finance and banking
    elif contains_any(text, [
        "upi transaction", "debited from your account",
        "credited to your account", "bank transaction",
        "account statement", "transaction alert",
    ]):
        if contains_any(text, ["debited", "withdrawn", "debit"]):
            subcategory = "Debit Alerts"
        elif contains_any(text, ["credited", "received", "credit"]):
            subcategory = "Credit Alerts"
        elif "upi" in text:
            subcategory = "UPI Transactions"
        else:
            subcategory = "Bank Transactions"

        return match(
            "Finance & Banking", subcategory, 0.97,
            "Bank transaction or account activity detected."
        )

    elif contains_any(text, [
        "emi due", "loan repayment", "loan statement",
        "loan application",
    ]):
        return match(
            "Finance & Banking", "Loan Notifications", 0.96,
            "Loan-related information detected."
        )

    # 7. Meetings and events
    elif contains_any(text, [
        "meeting invitation", "meeting scheduled",
        "meeting reminder", "join the meeting",
        "zoom meeting", "google meet invitation",
        "teams meeting",
    ]):
        if "reminder" in text:
            subcategory = "Meeting Reminders"
        else:
            subcategory = "Meeting Invitations"

        return match(
            "Meetings & Events", subcategory, 0.97,
            "Meeting invitation or reminder detected."
        )

    elif contains_any(text, [
        "webinar registration", "seminar registration",
        "conference registration", "hackathon registration",
        "workshop registration",
    ]):
        return match(
            "Meetings & Events", "Event Registration", 0.96,
            "Event or workshop registration detected."
        )

    # 8. Documents
    elif contains_any(text, [
        "aadhaar card", "pan card", "passport",
        "income certificate", "caste certificate",
        "domicile certificate", "document verification",
        "upload your documents", "document required",
    ]):
        if "income certificate" in text:
            subcategory = "Income Certificate"
        elif "caste certificate" in text:
            subcategory = "Caste Certificate"
        elif "aadhaar" in text:
            subcategory = "Aadhaar Related"
        elif "pan card" in text:
            subcategory = "PAN Related"
        elif "document verification" in text:
            subcategory = "Document Verification"
        else:
            subcategory = "Application Documents"

        return match(
            "Documents", subcategory, 0.96,
            "Personal or official document-related information detected."
        )

    # 9. Shopping and orders
    elif contains_any(text, [
        "order confirmed", "order shipped",
        "out for delivery", "delivered successfully",
        "return request", "refund processed",
        "order cancelled",
    ]):
        if "refund" in text:
            subcategory = "Refund Updates"
        elif "delivered" in text:
            subcategory = "Delivered Orders"
        elif "shipped" in text or "delivery" in text:
            subcategory = "Shipping Notifications"
        elif "cancelled" in text:
            subcategory = "Cancellation"
        elif "return" in text:
            subcategory = "Return Requests"
        else:
            subcategory = "Order Confirmation"

        return match(
            "Shopping & Orders", subcategory, 0.96,
            "Shopping order or delivery information detected."
        )

    # 10. Technology and development
    elif contains_any(text, [
        "pull request", "github repository",
        "gitlab pipeline", "build failed",
        "deployment failed", "code review",
    ]):
        if "pull request" in text:
            subcategory = "Pull Requests"
        elif "code review" in text:
            subcategory = "Code Reviews"
        elif "deployment" in text:
            subcategory = "Deployment Alerts"
        elif "pipeline" in text or "build failed" in text:
            subcategory = "CI/CD Alerts"
        else:
            subcategory = "GitHub Notifications"

        return match(
            "Technology & Development", subcategory, 0.97,
            "Software development notification detected."
        )

    # 11. Promotions
    # Use specific marketing language; do not classify every "welcome" email
    # as an advertisement.
    elif (
        "category_promotions" in labels
        or contains_any(text, [
            "special discount", "limited time offer", "promotional offer",
            "coupon code", "shop now", "sale ends", "free credits",
            "credits waiting", "exclusive offer", "special offer",
            "try it free", "start your free trial", "get started for free",
            "claim your free", "redeem your offer", "save up to",
            "percent off", "% off", "buy one get one", "bogo",
            "flash sale", "clearance sale", "seasonal sale",
            "discount code", "promo code", "use code",
            "early bird discount", "member-only offer",
            "limited time discount", "today only offer",
            "free shipping", "free delivery", "lowest price",
            "best deals", "deals of the day", "exclusive deal",
            "special pricing", "introductory offer", "launch offer",
            "upgrade now", "upgrade your plan", "plans and pricing",
            "subscribe today", "subscription offer", "save on your plan",
            "refer a friend", "referral bonus", "invite friends",
            "earn rewards", "bonus points", "loyalty rewards",
            "your free credits", "free trial available",
            "get 10 free credits", "credits are waiting",
            "you have free credits", "new product launch",
            "discover our latest", "check out our latest",
            "don't miss out", "do not miss out", "shop the collection",
            "limited stock", "ends tonight", "offer expires",
            "personalized recommendations", "recommended for you",
            "upgrade to premium", "unlock premium", "unlock more features",
            "start building for free", "build for free",
            "free plan", "free account", "free access",
        ])
    ):
        return match(
            "Promotions & Offers", "Promotional Emails", 0.94,
            "Promotional or marketing email detected."
        )

    # 12. Social media
    elif (
        "category_social" in labels
        or contains_any(text, [
            "new follower", "friend request",
            "mentioned you", "new comment on your post",
            "linkedin notification", "instagram notification",
        ])
    ):
        return match(
            "Social Media", "Community Updates", 0.94,
            "Social media notification detected."
        )

    # 13. School
    elif contains_any(text, [
        "school notice", "homework assigned",
        "school timetable", "parent teacher meeting",
        "school examination",
    ]):
        return match(
            "School & Students", "School Notices", 0.93,
            "School-related notice detected."
        )

    # 14. Government and official
    elif contains_any(text, [
        "government notification", "official gazette",
        "government scheme", "income tax department",
        "gst notification", "municipal notice",
           
    
    ]):
        
        
    
        return match(
            "Government & Official", "Official Notifications",
            0.94, "Government or official notification detected."
        )

    return result

