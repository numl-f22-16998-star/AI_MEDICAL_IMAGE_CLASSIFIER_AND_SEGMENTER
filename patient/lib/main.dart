import 'dart:convert';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';

/// Entry point for the Hospital Management System Patient Portal (Flutter).
///
/// Supports:
/// - Patient registration & sign in (Step 4)
/// - Appointment booking with optional medical image upload & status updates (Step 5)
/// - Diagnostic report viewing/printing (wired in Step 7)
void main() {
  runApp(const HmsPatientApp());
}

class HmsPatientApp extends StatelessWidget {
  const HmsPatientApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'HMS Patient Portal',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF0F766E)),
        useMaterial3: true,
      ),
      home: const PatientAuthGate(),
    );
  }
}

class PatientSession {
  final String token;
  final int id;
  final String fullName;
  final String email;
  final String role;

  const PatientSession({
    required this.token,
    required this.id,
    required this.fullName,
    required this.email,
    required this.role,
  });
}

class PatientAuthGate extends StatefulWidget {
  const PatientAuthGate({super.key});

  @override
  State<PatientAuthGate> createState() => _PatientAuthGateState();
}

class _PatientAuthGateState extends State<PatientAuthGate> {
  static const String apiBaseUrl = String.fromEnvironment(
    'HMS_API_URL',
    defaultValue: 'http://127.0.0.1:8000',
  );

  PatientSession? _session;
  bool _isRegisterMode = false;
  bool _isLoading = false;
  String? _errorMsg;

  final _nameCtrl = TextEditingController();
  final _emailCtrl = TextEditingController(text: 'patient@hms.local');
  final _passwordCtrl = TextEditingController(text: 'Patient123!');

  Future<void> _submitAuth() async {
    setState(() {
      _isLoading = true;
      _errorMsg = null;
    });

    final endpoint = _isRegisterMode ? '/api/auth/register' : '/api/auth/login';
    final body = _isRegisterMode
        ? {
            'full_name': _nameCtrl.text.trim(),
            'email': _emailCtrl.text.trim(),
            'password': _passwordCtrl.text,
          }
        : {
            'email': _emailCtrl.text.trim(),
            'password': _passwordCtrl.text,
          };

    try {
      final res = await http.post(
        Uri.parse('$apiBaseUrl$endpoint'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode(body),
      );

      final data = jsonDecode(res.body) as Map<String, dynamic>;
      if (res.statusCode >= 400) {
        setState(() => _errorMsg = (data['detail'] ?? 'Authentication failed').toString());
        return;
      }

      final user = data['user'] as Map<String, dynamic>;
      if (user['role'] != 'patient') {
        setState(() {
          _errorMsg = 'This Flutter portal is for Patients only. '
              'Clinicians & Admins should sign in on the web portal.';
        });
        return;
      }

      setState(() {
        _session = PatientSession(
          token: data['access_token'] as String,
          id: user['id'] as int,
          fullName: user['full_name'] as String,
          email: user['email'] as String,
          role: user['role'] as String,
        );
      });
    } catch (err) {
      setState(() => _errorMsg = 'Could not connect to HMS API: $err');
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  void _logout() {
    setState(() {
      _session = null;
      _errorMsg = null;
    });
  }

  @override
  Widget build(BuildContext context) {
    if (_session != null) {
      return PatientDashboardScreen(
        apiBaseUrl: apiBaseUrl,
        session: _session!,
        onLogout: _logout,
      );
    }

    return Scaffold(
      appBar: AppBar(title: const Text('HMS Patient Sign In')),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 420),
          child: Card(
            margin: const EdgeInsets.all(20),
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                    _isRegisterMode ? 'Patient Registration' : 'Patient Login',
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                  const SizedBox(height: 16),
                  if (_isRegisterMode) ...[
                    TextField(
                      controller: _nameCtrl,
                      decoration: const InputDecoration(
                        labelText: 'Full Name',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 12),
                  ],
                  TextField(
                    controller: _emailCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Email',
                      border: OutlineInputBorder(),
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: _passwordCtrl,
                    obscureText: true,
                    decoration: const InputDecoration(
                      labelText: 'Password',
                      border: OutlineInputBorder(),
                    ),
                  ),
                  if (_errorMsg != null) ...[
                    const SizedBox(height: 12),
                    Text(
                      _errorMsg!,
                      style: const TextStyle(color: Colors.red, fontSize: 13),
                    ),
                  ],
                  const SizedBox(height: 16),
                  FilledButton(
                    onPressed: _isLoading ? null : _submitAuth,
                    child: Text(_isLoading
                        ? 'Please wait...'
                        : (_isRegisterMode ? 'Create Patient Account' : 'Sign In')),
                  ),
                  TextButton(
                    onPressed: () {
                      setState(() {
                        _isRegisterMode = !_isRegisterMode;
                        _errorMsg = null;
                      });
                    },
                    child: Text(_isRegisterMode
                        ? 'Already registered? Sign In'
                        : 'New patient? Register here'),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class PatientReportScreen extends StatefulWidget {
  final String apiBaseUrl;
  final String token;
  final int appointmentId;

  const PatientReportScreen({
    super.key,
    required this.apiBaseUrl,
    required this.token,
    required this.appointmentId,
  });

  @override
  State<PatientReportScreen> createState() => _PatientReportScreenState();
}

class _PatientReportScreenState extends State<PatientReportScreen> {
  bool _loading = true;
  String? _error;
  Map<String, dynamic>? _report;

  @override
  void initState() {
    super.initState();
    _loadReport();
  }

  Future<void> _loadReport() async {
    try {
      final res = await http.get(
        Uri.parse('${widget.apiBaseUrl}/reports/api/by-appointment/${widget.appointmentId}'),
        headers: {'Authorization': 'Bearer ${widget.token}'},
      );
      final data = jsonDecode(res.body) as Map<String, dynamic>;
      if (res.statusCode >= 400) {
        setState(() {
          _error = (data['detail'] ?? 'Unable to load report').toString();
          _loading = false;
        });
        return;
      }
      setState(() {
        _report = data['report'] as Map<String, dynamic>;
        _loading = false;
      });
    } catch (err) {
      setState(() {
        _error = 'Error loading report: $err';
        _loading = false;
      });
    }
  }

  Uint8List? _decodeB64Image(String? raw) {
    if (raw == null || raw.isEmpty) return null;
    final clean = raw.contains(',') ? raw.split(',').last : raw;
    try {
      return base64Decode(clean);
    } catch (_) {
      return null;
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text('Diagnostic Report #${widget.appointmentId}'),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
              ? Center(child: Padding(padding: const EdgeInsets.all(24), child: Text(_error!)))
              : _buildReportBody(context),
    );
  }

  Widget _buildReportBody(BuildContext context) {
    final r = _report!;
    final cr = (r['clinical_report'] ?? {}) as Map<String, dynamic>;
    final doctor = r['doctor'] as Map<String, dynamic>;
    final appt = r['appointment'] as Map<String, dynamic>;
    final patient = (r['patient'] ?? {}) as Map<String, dynamic>;
    final scanBytes = _decodeB64Image(cr['medical_image_b64'] as String?);
    final printUrl = '${widget.apiBaseUrl}/reports/appointment/${widget.appointmentId}';
    final downloadUrl = '${widget.apiBaseUrl}/reports/appointment/${widget.appointmentId}/pdf';
    final verificationStatus =
        (cr['verification_status'] ?? 'Verified & Signed by Attending Physician').toString();

    return SingleChildScrollView(
      padding: const EdgeInsets.all(20),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 760),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Card(
                color: Colors.blueGrey.shade50,
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        (r['hospital_name'] ?? 'Clinical Diagnostic Hospital').toString(),
                        style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        'Report ID: ${r['report_id'] ?? '—'} • Issued: ${r['issued_at_display'] ?? r['issued_at'] ?? '—'}',
                        style: const TextStyle(fontSize: 12),
                      ),
                      if (patient['full_name'] != null)
                        Text(
                          'Patient: ${patient['full_name']} (${patient['age_gender'] ?? '—'}) • Complaint: ${appt['chief_complaint'] ?? '—'}',
                          style: const TextStyle(fontSize: 12),
                        ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 12),
              Card(
                color: Colors.green.shade50,
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        verificationStatus,
                        style: const TextStyle(fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 6),
                      if (cr['diagnosis_category'] != null)
                        Text('Impression Category: ${cr['diagnosis_category']}'),
                      Text(
                        'Final Clinical Diagnosis: ${cr['final_diagnosis']}',
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                      Text('Signing Physician: ${cr['signed_by_name'] ?? doctor['full_name']} (${doctor['department_label'] ?? doctor['specialty'] ?? 'Physician'})'),
                      if (cr['signed_at_display'] != null || cr['signed_off_at'] != null)
                        Text('Signed Off At: ${cr['signed_at_display'] ?? cr['signed_off_at']}'),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 12),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('Clinical Findings & Observations', style: TextStyle(fontWeight: FontWeight.bold)),
                      const SizedBox(height: 4),
                      Text((cr['clinical_findings'] ?? 'Reviewed by attending physician.').toString()),
                      const SizedBox(height: 12),
                      const Text("Doctor's Remarks & Clinical Advice", style: TextStyle(fontWeight: FontWeight.bold)),
                      const SizedBox(height: 4),
                      Text((cr['doctor_remarks'] ?? cr['doctor_notes'] ?? 'Follow standard clinical advice.').toString()),
                      const SizedBox(height: 12),
                      const Text('Recommended Follow-Up / Next Steps', style: TextStyle(fontWeight: FontWeight.bold)),
                      const SizedBox(height: 4),
                      Text((cr['recommended_followup'] ?? 'Follow up as scheduled.').toString()),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 12),
              if (scanBytes != null)
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text('Medical Scan Image', style: TextStyle(fontWeight: FontWeight.bold)),
                        const SizedBox(height: 10),
                        SizedBox(width: 260, child: Image.memory(scanBytes, fit: BoxFit.contain)),
                      ],
                    ),
                  ),
                ),
              const SizedBox(height: 12),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('Department: ${appt['department_label'] ?? appt['department']}'),
                      const SizedBox(height: 6),
                      SelectableText('View / Print Report URL: $printUrl'),
                      const SizedBox(height: 4),
                      SelectableText('Download Report URL: $downloadUrl'),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class PatientDashboardScreen extends StatefulWidget {
  final String apiBaseUrl;
  final PatientSession session;
  final VoidCallback onLogout;

  const PatientDashboardScreen({
    super.key,
    required this.apiBaseUrl,
    required this.session,
    required this.onLogout,
  });

  @override
  State<PatientDashboardScreen> createState() => _PatientDashboardScreenState();
}

class _PatientDashboardScreenState extends State<PatientDashboardScreen> {
  final ImagePicker _picker = ImagePicker();
  final _dateCtrl = TextEditingController(text: '2026-12-10');
  final _notesCtrl = TextEditingController();

  String _selectedModule = 'ovarian';
  Uint8List? _pickedImageBytes;
  String? _pickedImageName;

  bool _isSubmitting = false;
  bool _isLoadingAppts = false;
  String? _bannerMsg;
  List<dynamic> _appointments = [];

  @override
  void initState() {
    super.initState();
    _fetchAppointments();
  }

  Future<void> _fetchAppointments() async {
    setState(() => _isLoadingAppts = true);
    try {
      final res = await http.get(
        Uri.parse('${widget.apiBaseUrl}/api/appointments/'),
        headers: {'Authorization': 'Bearer ${widget.session.token}'},
      );
      if (res.statusCode == 200) {
        final decoded = jsonDecode(res.body) as Map<String, dynamic>;
        setState(() => _appointments = decoded['appointments'] as List<dynamic>);
      }
    } finally {
      if (mounted) setState(() => _isLoadingAppts = false);
    }
  }

  Future<void> _pickMedicalImage() async {
    final XFile? file = await _picker.pickImage(source: ImageSource.gallery);
    if (file == null) return;
    final bytes = await file.readAsBytes();
    setState(() {
      _pickedImageBytes = bytes;
      _pickedImageName = file.name;
    });
  }

  Future<void> _bookAppointment() async {
    setState(() {
      _isSubmitting = true;
      _bannerMsg = null;
    });
    try {
      final req = http.MultipartRequest(
        'POST',
        Uri.parse('${widget.apiBaseUrl}/api/appointments/'),
      );
      req.headers['Authorization'] = 'Bearer ${widget.session.token}';
      req.fields['module_type'] = _selectedModule;
      req.fields['preferred_date'] = _dateCtrl.text.trim();
      req.fields['symptoms_notes'] = _notesCtrl.text.trim();

      if (_pickedImageBytes != null && _pickedImageName != null) {
        req.files.add(http.MultipartFile.fromBytes(
          'image',
          _pickedImageBytes!,
          filename: _pickedImageName,
        ));
      }

      final streamed = await req.send();
      final res = await http.Response.fromStream(streamed);
      final data = jsonDecode(res.body) as Map<String, dynamic>;

      if (res.statusCode >= 400) {
        setState(() => _bannerMsg = (data['detail'] ?? 'Booking failed').toString());
        return;
      }

      setState(() {
        _bannerMsg = 'Appointment booked! Waiting for Admin doctor assignment.';
        _notesCtrl.clear();
        _pickedImageBytes = null;
        _pickedImageName = null;
      });
      await _fetchAppointments();
    } catch (err) {
      setState(() => _bannerMsg = 'Error booking appointment: $err');
    } finally {
      if (mounted) setState(() => _isSubmitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text('Patient Portal — ${widget.session.fullName}'),
        actions: [
          IconButton(
            onPressed: _fetchAppointments,
            icon: const Icon(Icons.refresh),
            tooltip: 'Refresh Appointments',
          ),
          IconButton(
            onPressed: widget.onLogout,
            icon: const Icon(Icons.logout),
            tooltip: 'Sign Out',
          ),
        ],
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(20),
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 760),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (_bannerMsg != null) ...[
                  Card(
                    color: Colors.teal.shade50,
                    child: Padding(
                      padding: const EdgeInsets.all(12),
                      child: Text(_bannerMsg!),
                    ),
                  ),
                  const SizedBox(height: 12),
                ],
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(20),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          'Book Diagnostic Appointment',
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                        const SizedBox(height: 12),
                        DropdownButtonFormField<String>(
                          value: _selectedModule,
                          decoration: const InputDecoration(
                            labelText: 'Diagnostic Screening Module',
                            border: OutlineInputBorder(),
                          ),
                          items: const [
                            DropdownMenuItem(value: 'ovarian', child: Text('Ovarian Ultrasound')),
                            DropdownMenuItem(value: 'retina', child: Text('Retina Fundus (DR)')),
                            DropdownMenuItem(value: 'chest_xray', child: Text('Chest X-Ray')),
                          ],
                          onChanged: (v) => setState(() => _selectedModule = v ?? 'ovarian'),
                        ),
                        const SizedBox(height: 12),
                        TextField(
                          controller: _dateCtrl,
                          decoration: const InputDecoration(
                            labelText: 'Preferred Date (YYYY-MM-DD)',
                            border: OutlineInputBorder(),
                          ),
                        ),
                        const SizedBox(height: 12),
                        TextField(
                          controller: _notesCtrl,
                          maxLines: 2,
                          decoration: const InputDecoration(
                            labelText: 'Symptoms / Clinical Notes',
                            border: OutlineInputBorder(),
                          ),
                        ),
                        const SizedBox(height: 12),
                        Row(
                          children: [
                            OutlinedButton.icon(
                              onPressed: _pickMedicalImage,
                              icon: const Icon(Icons.upload_file),
                              label: const Text('Upload Medical Image'),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Text(
                                _pickedImageName ?? 'Optional PNG/JPG/WEBP scan',
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 16),
                        FilledButton(
                          onPressed: _isSubmitting ? null : _bookAppointment,
                          child: Text(_isSubmitting ? 'Submitting...' : 'Book Appointment'),
                        ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 20),
                Text(
                  'My Appointments & Status Updates',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: 8),
                if (_isLoadingAppts)
                  const Center(child: Padding(padding: EdgeInsets.all(16), child: CircularProgressIndicator()))
                else if (_appointments.isEmpty)
                  const Card(
                    child: Padding(
                      padding: EdgeInsets.all(16),
                      child: Text('No appointments booked yet.'),
                    ),
                  )
                else
                  ..._appointments.map((appt) {
                    final status = (appt['status'] ?? 'pending').toString().toUpperCase();
                    final doctorName = appt['doctor_name'] ?? 'Awaiting Admin Assignment';
                    final isSignedOff = appt['status'] == 'signed_off';
                    return Card(
                      child: ListTile(
                        leading: const Icon(Icons.medical_services_outlined),
                        title: Text('#${appt['id']} • ${appt['module_type']} ($status)'),
                        subtitle: Text(
                          'Date: ${appt['preferred_date']} • Doctor: $doctorName\n'
                          'Image: ${appt['image_filename'] ?? 'None'}',
                        ),
                        isThreeLine: true,
                        trailing: isSignedOff
                            ? FilledButton.tonalIcon(
                                onPressed: () {
                                  Navigator.of(context).push(
                                    MaterialPageRoute(
                                      builder: (_) => PatientReportScreen(
                                        apiBaseUrl: widget.apiBaseUrl,
                                        token: widget.session.token,
                                        appointmentId: appt['id'] as int,
                                      ),
                                    ),
                                  );
                                },
                                icon: const Icon(Icons.description_outlined, size: 18),
                                label: const Text('Report'),
                              )
                            : null,
                      ),
                    );
                  }),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class PatientReportScreen extends StatefulWidget {
  final String apiBaseUrl;
  final String token;
  final int appointmentId;

  const PatientReportScreen({
    super.key,
    required this.apiBaseUrl,
    required this.token,
    required this.appointmentId,
  });

  @override
  State<PatientReportScreen> createState() => _PatientReportScreenState();
}

class _PatientReportScreenState extends State<PatientReportScreen> {
  bool _loading = true;
  String? _error;
  Map<String, dynamic>? _report;

  @override
  void initState() {
    super.initState();
    _loadReport();
  }

  Future<void> _loadReport() async {
    try {
      final res = await http.get(
        Uri.parse('${widget.apiBaseUrl}/reports/api/by-appointment/${widget.appointmentId}'),
        headers: {'Authorization': 'Bearer ${widget.token}'},
      );
      final data = jsonDecode(res.body) as Map<String, dynamic>;
      if (res.statusCode >= 400) {
        setState(() {
          _error = (data['detail'] ?? 'Unable to load report').toString();
          _loading = false;
        });
        return;
      }
      setState(() {
        _report = data['report'] as Map<String, dynamic>;
        _loading = false;
      });
    } catch (err) {
      setState(() {
        _error = 'Error loading report: $err';
        _loading = false;
      });
    }
  }

  Uint8List? _decodeB64Image(String? raw) {
    if (raw == null || raw.isEmpty) return null;
    final clean = raw.contains(',') ? raw.split(',').last : raw;
    try {
      return base64Decode(clean);
    } catch (_) {
      return null;
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text('Diagnostic Report #${widget.appointmentId}'),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
              ? Center(child: Padding(padding: const EdgeInsets.all(24), child: Text(_error!)))
              : _buildReportBody(context),
    );
  }

  Widget _buildReportBody(BuildContext context) {
    final r = _report!;
    final cr = (r['clinical_report'] ?? {}) as Map<String, dynamic>;
    final doctor = r['doctor'] as Map<String, dynamic>;
    final appt = r['appointment'] as Map<String, dynamic>;
    final patient = (r['patient'] ?? {}) as Map<String, dynamic>;
    final scanBytes = _decodeB64Image(cr['medical_image_b64'] as String?);
    final printUrl = '${widget.apiBaseUrl}/reports/appointment/${widget.appointmentId}';
    final downloadUrl = '${widget.apiBaseUrl}/reports/appointment/${widget.appointmentId}/pdf';
    final verificationStatus =
        (cr['verification_status'] ?? 'Verified & Signed by Attending Physician').toString();

    return SingleChildScrollView(
      padding: const EdgeInsets.all(20),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 760),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Card(
                color: Colors.blueGrey.shade50,
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        (r['hospital_name'] ?? 'Clinical Diagnostic Hospital').toString(),
                        style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        'Report ID: ${r['report_id'] ?? '—'} • Issued: ${r['issued_at_display'] ?? r['issued_at'] ?? '—'}',
                        style: const TextStyle(fontSize: 12),
                      ),
                      if (patient['full_name'] != null)
                        Text(
                          'Patient: ${patient['full_name']} (${patient['age_gender'] ?? '—'}) • Complaint: ${appt['chief_complaint'] ?? '—'}',
                          style: const TextStyle(fontSize: 12),
                        ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 12),
              Card(
                color: Colors.green.shade50,
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        verificationStatus,
                        style: const TextStyle(fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 6),
                      if (cr['diagnosis_category'] != null)
                        Text('Impression Category: ${cr['diagnosis_category']}'),
                      Text(
                        'Final Clinical Diagnosis: ${cr['final_diagnosis']}',
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                      Text('Signing Physician: ${cr['signed_by_name'] ?? doctor['full_name']} (${doctor['department_label'] ?? doctor['specialty'] ?? 'Physician'})'),
                      if (cr['signed_at_display'] != null || cr['signed_off_at'] != null)
                        Text('Signed Off At: ${cr['signed_at_display'] ?? cr['signed_off_at']}'),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 12),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('Clinical Findings & Observations', style: TextStyle(fontWeight: FontWeight.bold)),
                      const SizedBox(height: 4),
                      Text((cr['clinical_findings'] ?? 'Reviewed by attending physician.').toString()),
                      const SizedBox(height: 12),
                      const Text("Doctor's Remarks & Clinical Advice", style: TextStyle(fontWeight: FontWeight.bold)),
                      const SizedBox(height: 4),
                      Text((cr['doctor_remarks'] ?? cr['doctor_notes'] ?? 'Follow standard clinical advice.').toString()),
                      const SizedBox(height: 12),
                      const Text('Recommended Follow-Up / Next Steps', style: TextStyle(fontWeight: FontWeight.bold)),
                      const SizedBox(height: 4),
                      Text((cr['recommended_followup'] ?? 'Follow up as scheduled.').toString()),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 12),
              if (scanBytes != null)
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text('Medical Scan Image', style: TextStyle(fontWeight: FontWeight.bold)),
                        const SizedBox(height: 10),
                        SizedBox(width: 260, child: Image.memory(scanBytes, fit: BoxFit.contain)),
                      ],
                    ),
                  ),
                ),
              const SizedBox(height: 12),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('Department: ${appt['department_label'] ?? appt['department']}'),
                      const SizedBox(height: 6),
                      SelectableText('View / Print Report URL: $printUrl'),
                      const SizedBox(height: 4),
                      SelectableText('Download Report URL: $downloadUrl'),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
