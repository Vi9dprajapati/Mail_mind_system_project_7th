
"""
MailMind AI - Master Email Category Configuration

- Main categories and subcategories
- Important and Urgent are independent smart sections
- Existing database category IDs must never be replaced
"""

MASTER_CATEGORY_TREE = [
    {
        "name": "School & Students",
        "icon": "🏫",
        "color": "#3b82f6",
        "subs": [
            "School Notices", "Principal Notices", "Teacher Communication",
            "Class Teacher Messages", "Class Updates", "Homework",
            "Daily Assignments", "Project Work", "Practical Work",
            "Unit Tests", "Monthly Tests", "Half Yearly Exams",
            "Annual Exams", "Exam Timetable", "Exam Results",
            "Report Cards", "Marks & Grades", "Attendance Alerts",
            "Absence Notifications", "Parent Teacher Meeting",
            "PTM Notifications", "School Events", "Annual Function",
            "Sports Activities", "Competitions", "Olympiad Exams",
            "Science Exhibition", "Educational Trips", "School Holidays",
            "School Calendar", "Admission Notices", "Admission Forms",
            "Admission Confirmation", "Fee Notifications",
            "Fee Payment Receipts", "Transport Notifications",
            "Bus Route Updates", "ID Card", "Transfer Certificate",
            "Character Certificate", "Bonafide Certificate",
            "Scholarships", "Student Documents", "Library Notifications",
            "Hostel Notifications", "Disciplinary Notices",
            "Emergency Notices", "Other School Emails"
        ]
    },
    {
        "name": "Education & College",
        "icon": "🎓",
        "color": "#2563eb",
        "subs": [
            "College Notices", "HOD Notices", "Principal Notices",
            "Faculty Communication", "Department Notices", "Class Updates",
            "Assignments", "Lab Work", "Practical Exams", "Viva",
            "Projects", "Project Submission", "Internal Exams",
            "MST Exams", "Semester Exams", "University Exams",
            "Exam Timetable", "Exam Form", "Admit Card", "Exam Results",
            "Marks & Grades", "Revaluation", "Backlog Exams", "Attendance",
            "Attendance Shortage", "Timetable", "Academic Calendar",
            "Admission & Registration", "College Fees", "Fee Receipts",
            "Scholarships", "Education Courses", "Online Classes",
            "Workshops", "Seminars", "Technical Events", "College Events",
            "Industrial Visits", "Training Programs", "Internship Notices",
            "Placement Notices", "Student Meetings", "Parent Meetings",
            "College Holidays", "Certificates", "ID Cards", "Documents",
            "Other Education"
        ]
    },
    {
        "name": "Competitive Exams",
        "icon": "📝",
        "color": "#ec4899",
        "subs": [
            "Exam Notifications", "Recruitment Notifications",
            "Application Forms", "Online Registration",
            "Application Confirmation", "Application Fee",
            "Form Correction", "Eligibility Criteria", "Exam Date",
            "Exam Schedule", "Admit Card", "Exam Center",
            "Exam Instructions", "Syllabus", "Study Material",
            "Previous Year Papers", "Mock Tests", "Answer Key",
            "Objection Window", "Exam Results", "Cut Off", "Merit List",
            "Selection List", "Document Verification", "Physical Test",
            "Interview", "Final Selection", "Joining Instructions",
            "UPSC", "SSC", "Railway RRB", "Banking Exams", "IBPS",
            "SBI Exams", "MPPSC", "MPESB", "MP Police", "Defence Exams",
            "NDA", "CDS", "AFCAT", "GATE", "CAT", "JEE", "NEET", "CUET",
            "State Government Exams", "Other Competitive Exams"
        ]
    },
    {
        "name": "Career & Jobs",
        "icon": "💼",
        "color": "#22c55e",
        "subs": [
            "Job Notifications", "Job Opportunities",
            "Internship Opportunities", "Freelance Work",
            "Part Time Jobs", "Full Time Jobs", "Remote Jobs",
            "Work From Home", "Campus Placement", "Off Campus Placement",
            "Job Applications", "Application Confirmation",
            "Resume Shortlisting", "Interview Invitation",
            "Interview Schedule", "Interview Result", "Technical Interview",
            "HR Interview", "Selection Letter", "Offer Letter",
            "Salary Discussion", "Joining Letter", "Onboarding",
            "Background Verification", "Training", "Probation",
            "Employment Agreement", "Experience Letter",
            "Relieving Letter", "Resignation", "Career Guidance",
            "Other Career Emails"
        ]
    },
    {
        "name": "Certificates & Achievements",
        "icon": "🏆",
        "color": "#eab308",
        "subs": [
            "Course Certificates", "Internship Certificates",
            "Training Certificates", "Workshop Certificates",
            "Participation Certificates", "Achievement Certificates",
            "Competition Certificates", "Hackathon Certificates",
            "IEEE Certificates", "IEEE Membership",
            "IEEE Paper Submission", "Research Papers",
            "Conference Registration", "Conference Acceptance",
            "Paper Publication", "Publication Confirmation",
            "Awards", "Rewards", "Recognition",
            "Certificate Verification", "Certificate Delivery",
            "Other Achievements"
        ]
    },
    {
        "name": "Documents",
        "icon": "📄",
        "color": "#94a3b8",
        "subs": [
            "Aadhaar Related", "PAN Related", "Passport",
            "Driving Licence", "Voter ID", "Identity Verification",
            "Address Verification", "Educational Documents",
            "Marksheet", "Degree Certificate", "Transfer Certificate",
            "Migration Certificate", "Bonafide Certificate",
            "Character Certificate", "Birth Certificate",
            "Caste Certificate", "Income Certificate",
            "Domicile Certificate", "Bank Documents",
            "College Documents", "Government Documents",
            "Application Documents", "Document Upload Request",
            "Document Verification", "E-Signature",
            "Digital Documents", "Reports & Statements", "Other Documents"
        ]
    },
    {
        "name": "Finance & Banking",
        "icon": "🏦",
        "color": "#14b8a6",
        "subs": [
            "Bank Notifications", "Account Statements",
            "Bank Transactions", "Debit Alerts", "Credit Alerts",
            "UPI Transactions", "ATM Transactions", "Card Transactions",
            "Credit Card", "Debit Card", "Payment Confirmation",
            "Payment Failed", "Refunds", "Bank Charges",
            "Minimum Balance Alerts", "KYC Updates",
            "Loan Notifications", "EMI Reminders",
            "Interest Notifications", "Tax Notifications",
            "Investment Statements", "Insurance",
            "Financial Reports", "Other Banking"
        ]
    },
    {
        "name": "Security",
        "icon": "🔐",
        "color": "#ef4444",
        "subs": [
            "Security Alerts", "Login Alerts", "New Device Login",
            "OTP Verification", "Password Reset", "Password Changed",
            "Account Recovery", "Suspicious Activity",
            "Unauthorized Access", "Two Factor Authentication",
            "Account Verification", "Privacy Alerts",
            "Data Breach Alerts", "Account Locked",
            "Account Disabled", "Other Security"
        ]
    },
    {
        "name": "Meetings & Events",
        "icon": "📅",
        "color": "#8b5cf6",
        "subs": [
            "Meeting Invitations", "Meeting Reminders",
            "Meeting Rescheduled", "Meeting Cancelled",
            "Faculty Meetings", "Parent Meetings", "Student Meetings",
            "Team Meetings", "Webinars", "Seminars", "Conferences",
            "Workshops", "Technical Events", "Hackathons",
            "Competitions", "Event Registration", "Event Confirmation",
            "Event Schedule", "Event Reminders", "Event Certificates",
            "Deadlines", "Appointments", "Other Events"
        ]
    },
    {
        "name": "Government & Official",
        "icon": "🏛️",
        "color": "#64748b",
        "subs": [
            "Government Notices", "Government Schemes",
            "Government Jobs", "Official Notifications",
            "Government Applications", "Application Status",
            "Public Notices", "Legal Notifications", "Tax Department",
            "Income Tax", "GST Notifications", "Election Notifications",
            "Municipal Notices", "Official Communication",
            "Other Government"
        ]
    },
    {
        "name": "Shopping & Orders",
        "icon": "🛒",
        "color": "#f97316",
        "subs": [
            "Order Confirmation", "Order Updates",
            "Shipping Notifications", "Out for Delivery",
            "Delivered Orders", "Return Requests", "Return Confirmation",
            "Refund Updates", "Cancellation", "Payment Confirmation",
            "Invoices", "Shopping Support", "Product Warranty",
            "Product Registration", "Travel Bookings", "Hotel Bookings",
            "Ticket Bookings", "Subscriptions", "Other Shopping"
        ]
    },
    {
        "name": "Social Media",
        "icon": "🌐",
        "color": "#06b6d4",
        "subs": [
            "Facebook", "Instagram", "LinkedIn", "WhatsApp", "Telegram",
            "X / Twitter", "YouTube", "Discord", "Reddit",
            "Social Media Login", "Friend Requests", "Messages",
            "Comments", "Mentions", "Community Updates",
            "Newsletter", "Personal Communication", "Other Social"
        ]
    },
    {
        "name": "Promotions & Offers",
        "icon": "📢",
        "color": "#d946ef",
        "subs": [
            "Promotional Emails", "Discount Offers", "Coupons",
            "Marketing Campaigns", "Product Announcements",
            "Product Updates", "Newsletters", "Brand Updates",
            "Sales Notifications", "Special Offers", "Advertising",
            "Other Promotions"
        ]
    },
    {
        "name": "Technology & Development",
        "icon": "💻",
        "color": "#6366f1",
        "subs": [
            "GitHub Notifications", "GitLab Notifications",
            "Code Reviews", "Pull Requests", "Repository Updates",
            "CI/CD Alerts", "Deployment Alerts", "Domain & Hosting",
            "Cloud Services", "Server Monitoring", "API Notifications",
            "Database Alerts", "Software Updates", "App Notifications",
            "Developer Tools", "AI & Technology News",
            "Open Source Updates", "Bug Reports", "Technical Support",
            "Other Technology"
        ]
    },
    {
        "name": "Others",
        "icon": "📌",
        "color": "#a3a3a3",
        "subs": [
            "General Information", "Feedback & Survey",
            "Customer Support", "Service Notifications",
            "Uncategorized", "Spam / Suspicious",
            "Unknown Sender", "Other Emails"
        ]
    }
]


# Independent dashboard sections.
# These are NOT primary email categories.
SMART_SECTIONS = {
    "Important": {
        "field": "is_important",
        "icon": "⭐",
        "description": "Important emails from every category."
    },
    "Urgent": {
        "field": "is_urgent",
        "icon": "🚨",
        "description": "Emails requiring urgent attention."
    }
}


def get_all_category_names():
    return [item["name"] for item in MASTER_CATEGORY_TREE]


def get_all_subcategory_names():
    return {
        item["name"]: list(item["subs"])
        for item in MASTER_CATEGORY_TREE
    }


def get_flat_category_list():
    return [
        (item["name"], subcategory)
        for item in MASTER_CATEGORY_TREE
        for subcategory in item["subs"]
    ]


def get_category_tree():
    return MASTER_CATEGORY_TREE


def get_category_subcategories(category_name):
    for item in MASTER_CATEGORY_TREE:
        if item["name"] == category_name:
            return list(item["subs"])
    return []


def is_valid_category(category_name):
    return category_name in get_all_category_names()


def is_valid_subcategory(category_name, subcategory_name):
    return subcategory_name in get_category_subcategories(category_name)
