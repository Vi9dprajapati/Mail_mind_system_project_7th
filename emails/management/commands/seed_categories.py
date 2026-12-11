
from django.core.management.base import BaseCommand
from emails.models import EmailCategory, EmailSubCategory


CATEGORIES = {
    "Important": {
        "icon": "⭐",
        "subcategories": [
            "Interview", "Internship Opportunity", "Job Opportunity",
            "Exam Date", "Exam Notification", "Exam Form / Application",
            "Admit Card", "Exam Result", "Assignment / Submission",
            "Project Submission", "Document Required", "Certificate",
            "IEEE / Paper Submission", "Deadline", "Meeting",
            "Appointment", "Scholarship", "Selection / Shortlisting",
            "Offer Letter", "Joining / Onboarding", "Application Status",
            "Registration", "Fee Payment", "Important College Notice",
            "Urgent Action Required", "Event", "Competition / Hackathon",
            "Placement", "Training / Workshop", "Other Important"
        ]
    },
    "Competitive Exams": {
        "icon": "📝",
        "subcategories": [
            "Exam", "Form / Application", "Exam Notification",
            "Exam Date / Schedule", "Admit Card / Hall Ticket",
            "Exam Center", "Syllabus", "Eligibility", "Application Fee",
            "Form Correction", "Answer Key", "Result", "Cut Off",
            "Merit List", "Selection / Shortlisting",
            "Document Verification", "Physical Test", "Interview",
            "Preparation", "Study Material", "Previous Year Papers",
            "Recruitment", "Vacancy", "MP Police", "RRB", "SSC",
            "UPSC", "Banking", "Railway", "Defence", "State Exams",
            "Other Competitive Exam"
        ]
    },
    "Education & College": {
        "icon": "🎓",
        "subcategories": [
            "College Notices", "HOD Notices", "Teacher / Faculty",
            "Department Notices", "Assignments", "Lab / Practical",
            "Projects", "Viva / Practical Exam", "Exams", "Exam Date",
            "Exam Schedule", "Exam Form", "Admit Card", "Results / Marks",
            "Revaluation", "Attendance", "Timetable / Schedule",
            "Class Schedule", "Admission / Registration", "Fees & Payments",
            "Scholarships", "Education / Courses", "Workshops / Seminars",
            "Training", "College Events", "Parent Meeting", "Student Meeting",
            "Academic Calendar", "Holidays", "Certificates", "ID Card",
            "Documents", "Other Education"
        ]
    },
    "Career & Jobs": {
        "icon": "💼",
        "subcategories": [
            "Jobs", "Internships", "Interviews", "Job Application Updates",
            "Job Offers", "Job Selection / Offer", "Recruitment", "Placement",
            "Campus Placement", "Career Opportunities",
            "Freelance Opportunities", "Freelance / Part-time",
            "Joining / Onboarding", "Other Career"
        ]
    },
    "Certificates & Achievements": {
        "icon": "🏆",
        "subcategories": [
            "Certificates", "Certificate Verification", "IEEE",
            "IEEE Paper Submission", "Conference", "Conference / Publication",
            "Competition", "Competition / Hackathon", "Hackathon",
            "Awards", "Awards / Achievements", "Achievements", "Participation"
        ]
    },
    "Documents": {
        "icon": "📄",
        "subcategories": [
            "Documents", "Important Documents", "Important Attachments",
            "Forms", "Application Forms", "ID Documents",
            "ID / Verification Documents", "College Documents",
            "Official Documents", "Reports / Statements",
            "E-Sign / Digital Signature", "Other Documents"
        ]
    },
    "Finance & Banking": {
        "icon": "🏦",
        "subcategories": [
            "Bank Notices", "Bank Transactions", "Debit", "Credit",
            "Bank Alerts", "Invoices", "Payments / Bills", "Refunds",
            "Fees", "Financial Statements", "Loans / EMI",
            "Tax / Government Finance"
        ]
    },
    "Security": {
        "icon": "🔐",
        "subcategories": [
            "Security Alerts", "Login Alerts", "OTP / Verification",
            "Password / Account", "Account Activity", "Suspicious Activity",
            "Privacy / Data Alerts"
        ]
    },
    "Meetings & Events": {
        "icon": "📅",
        "subcategories": [
            "Meetings", "Parent Meeting", "Student Meeting",
            "Faculty Meeting", "Department Meeting", "Appointment / Meeting",
            "Events", "Conference", "Seminar", "Webinar", "Deadline",
            "Reminder", "Emergency", "Action Required", "Urgent", "Event"
        ]
    },
    "Government & Official": {
        "icon": "🏛️",
        "subcategories": [
            "Government Notices", "Government Documents",
            "Official Notifications", "Legal / Compliance",
            "Government Forms", "Official Communication",
            "Other Government"
        ]
    },
    "Shopping & Orders": {
        "icon": "🛒",
        "subcategories": [
            "Orders", "Shopping / Orders", "Order Confirmation",
            "Shipping / Delivery", "Return", "Returns / Cancellation",
            "Refund", "Cancellation", "Shopping Support",
            "Travel / Booking", "Subscriptions"
        ]
    },
    "Social Media": {
        "icon": "🌐",
        "subcategories": [
            "Social Media", "WhatsApp / Messaging", "Newsletter",
            "Community / Groups", "Personal", "Social Notifications"
        ]
    },
    "Promotions & Offers": {
        "icon": "📢",
        "subcategories": [
            "Promotions", "Offers / Discounts", "Coupons", "Marketing",
            "Newsletters", "Product Updates", "Advertising"
        ]
    },
    "Technology & Development": {
        "icon": "💻",
        "subcategories": [
            "Software / App Notifications", "GitHub / Developer",
            "Cloud / Hosting", "AI / Technology Updates",
            "System Notifications", "Developer Tools", "API / Service Alerts"
        ]
    },
    "Others": {
        "icon": "📌",
        "subcategories": [
            "General Information", "Feedback / Survey",
            "Support / Customer Service", "Spam / Suspicious",
            "Other / Uncategorized"
        ]
    }
}


class Command(BaseCommand):
    help = "Create MailMind AI email categories and subcategories"

    def handle(self, *args, **options):
        category_count = 0
        subcategory_count = 0

        for category_name, data in CATEGORIES.items():

            category, created = EmailCategory.objects.update_or_create(
                name=category_name,
                defaults={
                    "icon": data["icon"],
                    "is_active": True,
                }
            )

            if created:
                category_count += 1

            for sub_name in data["subcategories"]:
                _, sub_created = EmailSubCategory.objects.get_or_create(
                    category=category,
                    name=sub_name
                )

                if sub_created:
                    subcategory_count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Successfully processed {len(CATEGORIES)} categories. "
                f"New categories: {category_count}, "
                f"New subcategories: {subcategory_count}"
            )
        )
